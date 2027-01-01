const test = require("node:test");
const assert = require("node:assert");
const { page } = require("./app.js");
test("first page", () => {
  assert.deepStrictEqual(page([1,2,3,4,5], 1, 2), [1,2]);
  assert.deepStrictEqual(page([1,2,3,4,5], 3, 2), [5]);
});
