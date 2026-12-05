// The engine word on each trace step (pure: tested in web/tests/recorder.test.ts).
export function engineWord(engine: string, model: string | null) {
  if (engine.startsWith("granite")) return model ? `Granite · ${model}` : "Granite";
  if (engine === "code") return "code (fixed step)";
  if (engine === "template") return "template (faults.yaml)";
  if (engine.includes("cloud")) return engine; // e.g. "lyzr (cloud, opt-in)": the stage message writer
  return "rules (fixed plan)";
}

/** Who drives a case: the planner (Granite), the fixed plan, or the alarm's case waiting for the owner's answer. */
export function driverWord(driver: string | null | undefined) {
  if (driver === "planner") return "planner";
  if (driver === "alert") return "waiting for the owner's answer";
  return "fixed plan";
}
