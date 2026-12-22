import { createContext, use } from 'react';
import { type PlantTime, timeIn } from '@/lib/time';

/** The time of the plant that what is inside is about. Outside any plant: this console's own. */
export const PlantTimeContext = createContext<PlantTime>(timeIn(null));

export const usePlantTime = (): PlantTime => use(PlantTimeContext);
