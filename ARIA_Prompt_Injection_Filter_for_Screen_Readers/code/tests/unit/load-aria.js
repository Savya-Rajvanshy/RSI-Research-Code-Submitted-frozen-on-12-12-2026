/*
 * Loads the DOM-free Project ARIA modules into Node for unit testing.
 * The extension files attach themselves to globalThis.ProjectARIA.
 */
'use strict';

const path = require('path');

const SRC = path.join(__dirname, '..', '..', 'extension', 'src');
const MODULES = [
  'shared/namespace.js',
  'config/rules.js',
  'shared/utils.js',
  'detection/scorer.js',
  'detection/decision-engine.js'
];

for (const m of MODULES) require(path.join(SRC, m));

module.exports = globalThis.ProjectARIA;
