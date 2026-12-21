/**
 * What the attackers really did, from the attack table of HAI 21.03 in the dataset's own manual ("HAI Security
 * Dataset, Technical Details", A501 to A512). Every attack in this file is two at once. The start times and
 * durations in that table match the labels to the second. The manual's P2_LCV01D is P3_LCV01D in the data.
 */
export const attackNotes: Readonly<Record<string, string>> = {
  A501: 'Attackers moved the boiler’s pressure valve and changed the turbine’s vibration trip limit.',
  A502: 'Attackers moved the boiler’s flow valve, froze its flow reading and changed the turbine’s speed command.',
  A503: 'Attackers changed the tank level setpoint, replayed old level readings and changed the turbine’s speed command.',
  A504: 'Attackers moved the boiler’s flow valve and a water treatment valve.',
  A505: 'Attackers changed the tank level setpoint and kept nudging the turbine’s speed setpoint.',
  A506: 'Attackers changed the turbine’s speed command, froze its speed reading and moved a water treatment valve.',
  A507: 'Attackers kept nudging the turbine’s speed setpoint and changed its vibration trip limit.',
  A508: 'Attackers moved two boiler valves in short bursts.',
  A509: 'Attackers changed the boiler’s pressure setpoint and moved its pressure valve.',
  A510: 'Attackers changed the tank level setpoint, moved the level valve and replayed old level readings.',
  A511: 'Attackers changed the turbine’s overspeed trip limit and moved a water treatment valve.',
  A512: 'Attackers changed the boiler’s flow setpoint, moved its flow valve and froze its flow reading.',
};
