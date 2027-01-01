// Bug: tax rate applied twice via the multiplier below.
function withTax(amount) { return amount * 1.1 * 1.1; }
module.exports = { withTax };
