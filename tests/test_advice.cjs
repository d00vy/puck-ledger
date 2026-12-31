"use strict";
// Exercise the actual browser recommendation function without a DOM dependency.
const { test } = require("node:test");
const assert = require("node:assert/strict");
const vm = require("node:vm");
const fs = require("node:fs");
const path = require("node:path");

const src = fs.readFileSync(path.join(__dirname, "../static/app.js"), "utf8");
const start = src.indexOf("function recommend(");
const end = src.indexOf("function advice(");
assert.ok(start >= 0 && end > start, "recommendation source boundaries");
const context = vm.createContext({});
vm.runInContext(src.slice(start, end), context);
const recommend = vm.runInContext("recommend", context);

function shot(changes = {}) {
  return {
    id: 2, person: "Demo barista", beans: "Example medium roast",
    roast_date: "2026-12-20", grind: 8, inner_grind: null, dose: 18,
    yield_g: 36, seconds: 28, method: "Manual", taste: "Not tasted",
    body: "Not recorded", rating: null, ...changes,
  };
}

test("slow shot suggests one coarser step, not guesswork about taste", () => {
  const r = recommend(shot({ seconds: 47 }));
  assert.match(r.action, /^Grind 9/);
  assert.match(r.why, /not a prediction of flavor/);
});

test("fast normal-yield shot suggests a finer step", () => {
  assert.match(recommend(shot({ seconds: 17 })).action, /^Grind 7/);
});

test("near-choke with a prior lower dose standardizes dose first", () => {
  const previous = shot({ id: 1, dose: 17, grind: 7, yield_g: 34 });
  assert.match(recommend(shot({ yield_g: 2 }), [previous]).action, /^Reduce dose to 17 g/);
});

test("repeat a successful recent recipe after one-off variation", () => {
  const previous = shot({ id: 1, taste: "Balanced", body: "Just right", rating: 5 });
  const result = recommend(shot({ taste: "Bitter" }), [previous]);
  assert.match(result.action, /last good recipe/);
});

test("balanced, high-rated shot is a baseline even if slow", () => {
  const result = recommend(shot({ taste: "Balanced", body: "Just right", rating: 5, seconds: 45 }));
  assert.match(result.action, /baseline/);
});

test("changed bean, person or roast date is excluded from comparison", () => {
  const others = [shot({ id: 1, beans: "Other beans" }), shot({ id: 1, person: "Other barista" }), shot({ id: 1, roast_date: "" })];
  const result = recommend(shot(), others);
  assert.match(result.context, /^First recorded/);
});

test("confounded previous changes are called out", () => {
  const previous = shot({ id: 1, method: "Auto double", grind: 7, dose: 17 });
  assert.match(recommend(shot(), [previous]).context, /don't attribute the result to grind alone/);
});

test("near-choke, upper grinder limit and untasted shot are handled", () => {
  assert.match(recommend(shot({ yield_g: 1, grind: 100 })).action, /Recheck grinder range/);
  assert.match(recommend(shot()).action, /Keep this setup/);
});

// Use the exact weight parsing and subtraction helpers used by the form.
const tareStart = src.indexOf("function gramsInput(");
const tareEnd = src.indexOf("function clearGross(");
assert.ok(tareStart >= 0 && tareEnd > tareStart, "tare helper boundaries");
vm.runInContext(src.slice(tareStart, tareEnd), context);
const gramsInput = vm.runInContext("gramsInput", context);
const netWeight = vm.runInContext("netWeight", context);

test("gross minus matching equipment is rounded to a tenth of a gram", () => {
  assert.equal(netWeight(gramsInput("520.4"), gramsInput("539.2"), true), 18.8);
  assert.equal(netWeight(gramsInput("150,1"), gramsInput("188.5"), false), 38.4);
});

test("incomplete and implausible measurements cannot overwrite shot data", () => {
  assert.equal(gramsInput(""), null);
  for (const value of ["abc", "NaN", "1e2", "-1", "0", "5001"]) {
    assert.throws(() => gramsInput(value));
  }
  assert.throws(() => netWeight(null, 540, true), /first/);
  assert.throws(() => netWeight(150, 140, false), /outside/);
  assert.throws(() => netWeight(520, 580, true), /outside/);
  assert.throws(() => netWeight(150, 451, false), /outside/);
});
