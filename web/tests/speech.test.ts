// Ask Dhadkan's browser voice and microphone: which voice reads a language, and which recogniser hears it.
import { test } from "node:test";
import assert from "node:assert/strict";
import { hearTag, pickVoice } from "../src/ui/speech.ts";

const voices = ["en-US", "en-IN", "hi-IN", "bn_BD", "bn-IN", "ta-IN", "mr-IN"].map((lang) => ({ lang }));

test("a language is read by its own voice, the Indian one first", () => {
  assert.equal(pickVoice("ta", voices)?.lang, "ta-IN");
  assert.equal(pickVoice("en", voices)?.lang, "en-IN");
  assert.equal(pickVoice("bn", voices)?.lang, "bn-IN");
  assert.equal(pickVoice("bn", [{ lang: "bn_BD" }])?.lang, "bn_BD");
});

test("Hinglish and Bhojpuri are read by the Hindi voice, Konkani by the Marathi one", () => {
  assert.equal(pickVoice("hi_latn", voices)?.lang, "hi-IN");
  assert.equal(pickVoice("bho", voices)?.lang, "hi-IN");
  assert.equal(pickVoice("kok", voices)?.lang, "mr-IN");
});

test("no voice is better than the wrong one", () => {
  for (const lang of ["te", "ur", "kha", "lus", "mni", "sat"] as const)
    assert.equal(pickVoice(lang, voices), null);
});

test("the browser hears the languages its speech service has, and only those", () => {
  assert.equal(hearTag("ta"), "ta-IN");
  assert.equal(hearTag("bho"), "hi-IN");
  assert.equal(hearTag("tcy"), "kn-IN");
  for (const lang of ["kha", "lus", "mni", "sat", "sd", "or"] as const) assert.equal(hearTag(lang), null);
});
