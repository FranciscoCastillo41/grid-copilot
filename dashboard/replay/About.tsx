import { useState } from 'react';
import { Button } from '@/ui/Button';
import { Popup } from '@/ui/Popup';
import styles from './About.module.css';
import type { Player } from './player';

const LINKS = {
  code: 'https://github.com/FranciscoCastillo41/grid-copilot',
  data: 'https://github.com/icsdataset/hai',
  licence: 'https://creativecommons.org/licenses/by-sa/4.0/',
};

/** What is real here, what is not, and whose data it is. */
export function About({ player }: { player: Player }) {
  const [open, setOpen] = useState(false);
  return (
    <Popup label="About this replay" open={open} onOpenChange={setOpen} trigger={<Button>About</Button>}>
      <div className={styles.about}>
        <h2 className={styles.title}>About this replay</h2>
        <p>
          The sensor data was recorded on HAI, a real boiler, turbine and water loop built for security
          research. The last of its five test files plays here, {player.total} attacks from July 2020. The
          quiet hours between them are skipped. Times are the testbed’s own, in Korea.
        </p>
        <p>
          <strong>Real:</strong> every alarm, score and reading. They come from this project’s detector and
          alert service, run on that data. It caught {player.caught} of these {player.total} attacks, and the
          missed ones play too. Tags outside an alarm’s top three were kept once in ten seconds. Older alarms
          were judged by the dataset’s own labels.
        </p>
        <p>
          <strong>Not real:</strong> the copilot’s explanations. They are examples prepared for this page. The
          copilot’s own model has not run on this data. Each one passed the copilot’s check that its numbers
          are in the alarm’s data.
        </p>
        <p>
          Try acknowledging an alarm. Nothing you do is sent anywhere. Your name and display choices are kept
          in this browser.
        </p>
        <p>
          <a href={LINKS.code}>Code</a>. Data: <a href={LINKS.data}>HAI 21.03</a> by the Affiliated Institute
          of ETRI, <a href={LINKS.licence}>CC BY-SA 4.0</a>, turned into alarms by this project and shared
          under the same licence.
        </p>
      </div>
    </Popup>
  );
}
