# Help build a better directing workspace

Director brings visual planning, prompt writing and production handoff together. Contributions should make that creative workflow clearer, more capable or easier to use.

## Choose the development line

The working code base is **main**. Start any feature branch from the current `main` baseline.

Use Python 3.10 or newer and a virtual environment. Install the project with `python -m pip install .`. For release packaging, install `build` and run `python -m build`.

## Keep the user’s work at the center

Preserve project media, prompt edits and timeline associations. Keep expensive media and disk work off the UI thread. Handle stale asynchronous results so they cannot replace a newer project or draft. Keep API keys out of logs and exports.

Describe changes in terms of the resulting user behavior. Keep the user documentation focused on capabilities and usage; place implementation rationale and validation in the pull request.

## Verification

For design work, use only minor, focused UI checks with isolated XDG directories.
Verify the installed artifact when packaging changes.

## Keep the product guide current

Update the illustrated guide that describes the changed capability. Capture the current native UI with demonstration data, keep API keys and personal project information out of screenshots, and check every image and link before publishing.

`scripts/capture_docs.py` reproduces the Aurora demonstration screenshots without provider calls. Run it with Qt available and isolated application directories. The demo prompts are locally authored examples, and the review clip is sample media rather than an AI-generated output claim.

Include the user-visible result and relevant validation in the pull request description. For a package release, verify the installed wheel as well as the source checkout.

## Dialog responsiveness

Every dialog request must produce immediate visible feedback. Show the dialog
shell immediately or show an opening indicator before starting any work that
could delay it. This applies to every cause of delay, including queued work,
disk and network access, initialization and shutdown. Keep the event loop
responsive. Show the current operation and measurable progress where available,
with animated activity and elapsed time during waits of unknown length.
Never silently abandon a dialog request. If opening fails, explain the problem
and leave a usable retry or recovery path. Check slow, failed and successful
launches, including the interval before the dialog first appears.
