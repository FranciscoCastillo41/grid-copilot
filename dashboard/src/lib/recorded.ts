/** Whether this build is the public replay of recorded attacks (ADR 0023): nothing in it is live. */
export const RECORDED = import.meta.env.MODE === 'replay';

/** Where the recorded plant stands, so its times read as in the dataset's manual. Elsewhere: the console's own. */
export const TIME_ZONE = RECORDED ? 'Asia/Seoul' : undefined;
