//! Runs the read stage on several cores while keeping row order.
//!
//! ```text
//! reader thread ──chunks──▶ N parser threads ──batches──▶ caller (in order)
//!  (gunzip, cut)             (CSV + float parsing)         (validate, write)
//! ```
//!
//! Decompression cannot be split (gzip is one stream), so one thread does it
//! and only cuts the text into line-aligned chunks. Parsing, the costly part,
//! fans out. Each chunk carries a sequence number and the caller gets batches
//! back in that order, so validation (which needs the previous row) and the
//! output bytes are the same as a single-threaded run. A fixed pool of
//! permits caps the chunks in flight, reorder buffer included, so a slow
//! writer or a slow chunk applies backpressure instead of growing memory.

use std::collections::BTreeMap;
use std::panic::{AssertUnwindSafe, catch_unwind};
use std::sync::mpsc::{Receiver, SyncSender, sync_channel};
use std::sync::{Arc, Mutex, PoisonError};

use arrow_array::RecordBatch;
use hai_schema::IssueCounts;

use crate::IngestError;
use crate::read::CsvBatchReader;

type Parsed = Result<(Option<RecordBatch>, IssueCounts), IngestError>;

/// Read all of `reader` with `threads` parser threads, calling `on_batch`
/// for each chunk in file order with its batch (`None` if the chunk held no
/// usable rows) and its read-stage counts.
///
/// # Errors
/// The first I/O or parse failure, or any error `on_batch` returns. Either
/// stops every thread.
pub fn for_each_batch(
    mut reader: CsvBatchReader,
    threads: usize,
    mut on_batch: impl FnMut(Option<RecordBatch>, &IssueCounts) -> Result<(), IngestError>,
) -> Result<(), IngestError> {
    let parser = reader.parser();
    // Small inputs (one chunk) or one thread: parse inline. Spawning threads
    // would cost more than it saves.
    let first = reader.next_chunk()?;
    let second = match &first {
        Some(_) if threads > 1 => reader.next_chunk()?,
        _ => None,
    };
    if threads <= 1 || second.is_none() {
        let mut chunk = first;
        while let Some(bytes) = chunk {
            let mut issues = IssueCounts::default();
            let batch = parser.parse(&bytes, &mut issues)?;
            on_batch(batch, &issues)?;
            chunk = if threads <= 1 {
                reader.next_chunk()?
            } else {
                None
            };
        }
        return Ok(());
    }
    let mut head = [first, second].into_iter().flatten();
    run_threads(
        move || match head.next() {
            Some(chunk) => Ok(Some(chunk)),
            None => reader.next_chunk(),
        },
        |chunk, issues| parser.parse(chunk, issues),
        threads,
        on_batch,
    )
}

/// The threaded path of [`for_each_batch`], over any source of chunks and any parser.
fn run_threads(
    mut next_chunk: impl FnMut() -> Result<Option<Vec<u8>>, IngestError> + Send,
    parse: impl Fn(&[u8], &mut IssueCounts) -> Result<Option<RecordBatch>, IngestError> + Sync,
    threads: usize,
    mut on_batch: impl FnMut(Option<RecordBatch>, &IssueCounts) -> Result<(), IngestError>,
) -> Result<(), IngestError> {
    let parse = &parse;
    std::thread::scope(|scope| {
        let (chunk_tx, chunk_rx) = sync_channel::<(u64, Vec<u8>)>(threads * 2);
        let (batch_tx, batch_rx) = sync_channel::<(u64, Parsed)>(threads * 2);
        let chunk_rx = Arc::new(Mutex::new(chunk_rx));
        // Permits cap the chunks in flight (queued, parsing, or waiting in
        // the reorder buffer), so one slow chunk cannot let the rest pile up.
        let in_flight = threads * 4;
        let (permit_tx, permit_rx) = sync_channel::<()>(in_flight);
        for _ in 0..in_flight {
            // Cannot fail: the channel has room for every permit and the
            // receiver is alive.
            let _ = permit_tx.send(());
        }

        let reader_thread = scope.spawn(move || -> Result<(), IngestError> {
            let mut seq = 0u64;
            while let Some(chunk) = next_chunk()? {
                // Either recv or send fails only once the consumer has stopped.
                if permit_rx.recv().is_err() || chunk_tx.send((seq, chunk)).is_err() {
                    break;
                }
                seq += 1;
            }
            Ok(())
        });

        for _ in 0..threads {
            let chunk_rx = Arc::clone(&chunk_rx);
            let batch_tx = batch_tx.clone();
            scope.spawn(move || {
                while let Some((seq, chunk)) = next_job(&chunk_rx) {
                    let mut issues = IssueCounts::default();
                    // A panic must still deliver something for this chunk: the consumer waits for
                    // it in order while holding every later one, and the reader waits for permits.
                    let parsed = catch_unwind(AssertUnwindSafe(|| parse(&chunk, &mut issues)))
                        .unwrap_or(Err(IngestError::WorkerLost(seq)))
                        .map(|b| (b, issues));
                    if batch_tx.send((seq, parsed)).is_err() {
                        break;
                    }
                }
            });
        }
        // Only the parsers may hold these now: when they exit, the reader's
        // sends fail and it stops, and the batch channel closes.
        drop(chunk_rx);
        drop(batch_tx);

        let consumed = consume_in_order(&batch_rx, &permit_tx, &mut on_batch);
        // If we stopped early: unblock the parsers and the reader.
        drop(batch_rx);
        drop(permit_tx);
        let read = reader_thread
            .join()
            .unwrap_or_else(|panic| std::panic::resume_unwind(panic));
        // A consumer error is the more specific one; report it first.
        consumed.and(read)
    })
}

fn next_job(rx: &Mutex<Receiver<(u64, Vec<u8>)>>) -> Option<(u64, Vec<u8>)> {
    // A poisoned lock means another parser panicked; the receiver is still usable.
    rx.lock()
        .unwrap_or_else(PoisonError::into_inner)
        .recv()
        .ok()
}

fn consume_in_order(
    rx: &Receiver<(u64, Parsed)>,
    permits: &SyncSender<()>,
    on_batch: &mut impl FnMut(Option<RecordBatch>, &IssueCounts) -> Result<(), IngestError>,
) -> Result<(), IngestError> {
    let mut pending: BTreeMap<u64, Parsed> = BTreeMap::new();
    let mut next = 0u64;
    for (seq, parsed) in rx {
        pending.insert(seq, parsed);
        // Errors surface in file order too, so the reported one is stable.
        while let Some(parsed) = pending.remove(&next) {
            next += 1;
            let (batch, issues) = parsed?;
            on_batch(batch, &issues)?;
            // The reader may be gone already; that is fine.
            let _ = permits.send(());
        }
    }
    // Every sender is gone. Anything still waiting means a chunk was lost.
    match pending.keys().next() {
        None => Ok(()),
        Some(_) => Err(IngestError::WorkerLost(next)),
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use std::fmt::Write;
    use std::path::Path;
    use std::time::Duration;

    use hai_schema::SourceTz;

    fn reader(rows: usize, batch_rows: usize) -> CsvBatchReader {
        let mut csv = String::from("time,a\n");
        for s in 0..rows {
            writeln!(csv, "1970-01-01 00:00:00,{s}").unwrap();
        }
        CsvBatchReader::from_reader(
            Box::new(std::io::Cursor::new(csv.into_bytes())),
            Path::new("t.csv"),
            SourceTz::UTC,
            batch_rows,
        )
        .unwrap()
    }

    /// `n` chunks holding their own index as text, for driving `run_threads` without a CSV.
    fn numbered_chunks(n: u32) -> impl FnMut() -> Result<Option<Vec<u8>>, IngestError> + Send {
        let mut chunks = (0..n).map(|i| i.to_string().into_bytes());
        move || Ok(chunks.next())
    }

    /// Regression: a parser panic used to leave the reader waiting for a permit forever, once the file had
    /// more chunks than permits.
    #[test]
    fn parser_panic_is_an_error_not_a_hang() {
        let (done_tx, done_rx) = std::sync::mpsc::channel();
        std::thread::spawn(move || {
            let parse = |chunk: &[u8], _: &mut IssueCounts| {
                assert!(chunk != b"3", "deliberate test panic");
                Ok(None)
            };
            let _ = done_tx.send(run_threads(numbered_chunks(100), parse, 2, |_, _| Ok(())));
        });
        let result = done_rx
            .recv_timeout(Duration::from_secs(30))
            .expect("run_threads hung after a parser panic");
        assert!(matches!(result, Err(IngestError::WorkerLost(3))));
    }

    #[test]
    fn a_missing_chunk_is_reported() {
        let (batch_tx, batch_rx) = sync_channel(4);
        let (permit_tx, _permit_rx) = sync_channel(4);
        for seq in [0, 2] {
            batch_tx
                .send((seq, Ok((None, IssueCounts::default()))))
                .unwrap();
        }
        drop(batch_tx);
        let result = consume_in_order(&batch_rx, &permit_tx, &mut |_, _| Ok(()));
        assert!(matches!(result, Err(IngestError::WorkerLost(1))));
    }

    /// While the first chunk is stuck, the rest may be read only up to the permit limit, or a slow chunk
    /// would pull the whole file into memory.
    #[test]
    fn chunks_in_flight_are_capped_while_one_is_slow() {
        let threads = 2;
        let cap = threads * 4;
        let (over_tx, over_rx) = std::sync::mpsc::channel();
        let over_rx = Mutex::new(over_rx);
        let mut chunks = numbered_chunks(100);
        let mut pulled = 0;
        let source = move || {
            // The reader holds one chunk beyond the cap while it waits for a permit.
            if pulled == cap + 1 {
                let _ = over_tx.send(());
            }
            pulled += 1;
            chunks()
        };
        // The first chunk is released by an overrun, or by the timeout when there is none.
        let overran = Mutex::new(false);
        let parse = |chunk: &[u8], _: &mut IssueCounts| {
            if chunk == b"0" {
                let signal = over_rx
                    .lock()
                    .unwrap()
                    .recv_timeout(Duration::from_millis(500));
                *overran.lock().unwrap() = signal.is_ok();
            }
            Ok(None)
        };
        let mut batches = 0;
        run_threads(source, parse, threads, |_, _| {
            batches += 1;
            Ok(())
        })
        .unwrap();
        assert_eq!(batches, 100);
        assert!(
            !*overran.lock().unwrap(),
            "read past {cap} chunks in flight"
        );
    }

    /// Regression: a consumer error used to leave the reader blocked forever.
    #[test]
    fn consumer_error_stops_every_thread() {
        let mut calls = 0;
        let result = for_each_batch(reader(20_000, 7), 2, |_, _| {
            calls += 1;
            if calls == 3 {
                Err(IngestError::TimeAxis("stop".into()))
            } else {
                Ok(())
            }
        });
        assert!(matches!(result, Err(IngestError::TimeAxis(_))));
    }

    #[test]
    fn batches_arrive_in_file_order() {
        let mut rows = 0u64;
        let mut first_values = Vec::new();
        for_each_batch(reader(5_000, 13), 4, |batch, issues| {
            rows += issues.rows_read;
            if let Some(b) = batch {
                let col = arrow_array::cast::AsArray::as_primitive::<arrow_array::types::Float64Type>(b.column(1));
                first_values.push(col.value(0));
            }
            Ok(())
        })
        .unwrap();
        assert_eq!(rows, 5_000);
        let expected: Vec<f64> = (0..5_000u32).step_by(13).map(f64::from).collect();
        assert_eq!(first_values, expected);
    }
}
