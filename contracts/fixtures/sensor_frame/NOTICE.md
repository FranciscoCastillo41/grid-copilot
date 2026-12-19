# Golden fixture: `sensor_frame.v1`

Output of `ingest/` on `ingest/tests/fixtures/hai-21.03/{train1,test1}.csv.gz`: the first 600 seconds of HAI
21.03 `train1` and a 600-second slice of `test1` containing 192 labelled attack seconds.

Source: HAI dataset, https://github.com/icsdataset/hai, licensed CC BY-SA 4.0. These derived files carry the
same license. See `ingest/tests/fixtures/hai-21.03/NOTICE.md`.

Do not edit by hand. Regenerate with `UPDATE_GOLDEN=1 cargo nextest run -p hai-ingest --test contract`
(only as part of a contract change; see `contracts/sensor_frame/README.md`).
