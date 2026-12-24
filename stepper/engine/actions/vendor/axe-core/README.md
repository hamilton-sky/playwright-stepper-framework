# axe-core 4.14.1

`axe.min.js`, `LICENSE` and `LICENSE-3RD-PARTY.txt` are unmodified files from the npm
package [`axe-core`](https://github.com/dequelabs/axe-core) 4.14.1, © Deque Systems, under
the Mozilla Public License 2.0. The rest of Stepper is MIT. The source for this version is at
https://github.com/dequelabs/axe-core/tree/v4.14.1.

`assert_accessible` (`stepper/engine/actions/accessibility.py`) runs it inside the page.

To update: `npm pack axe-core@<version>`, copy the three files here unchanged, change the
version above and `AXE_VERSION` in `accessibility.py`, and run
`pytest stepper/tests/test_accessibility_in_browser.py`.
