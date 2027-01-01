const test = require("node:test");
const assert = require("node:assert");
const { withTax } = require("./tax.js");
test("10% tax once", () => assert.strictEqual(withTax(100), 110.00000000000001));
