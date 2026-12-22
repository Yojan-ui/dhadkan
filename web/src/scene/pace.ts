// When to draw. A screen that refreshes 120 times a second asks for a picture every 8 ms. This scene takes about
// 10 ms on a laptop, so it would hit some of those beats and miss others, which the eye sees as stutter. Drawing
// on every second beat keeps the time between pictures even. Screens up to 100 Hz are drawn at their own rate.
export const MIN_GAP = 10; // ms

/** Draw on this beat? `last` is the time of the last beat that was drawn. */
export const due = (now: number, last: number) => now - last >= MIN_GAP;
