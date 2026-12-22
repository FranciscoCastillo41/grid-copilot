/** Whether this build is the public replay of recorded attacks (ADR 0023): nothing in it is live. */
export const RECORDED = import.meta.env.MODE === 'replay';
