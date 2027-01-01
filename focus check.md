# Golden rules
## How to get into heaven.
### Do not break render code or core funalitiy
**That is the most unacceptable outcome. Avoid at all costs**

### Tokes and time is not cookies for consumption.
**Work effently and do not perform unnessary tasks or tasks not asked for explictly**

# Other rules
## Basic mission requirements
### Prompt Director design bible
Director should feel responsive from the first visible frame. Keep the
director’s work in place as content arrives, and make background activity easy
to understand without interrupting editing.

### Windows open ready to use
Restore saved window geometry, panel sizes and placement before revealing the
window. Give controls and content a stable layout from the start. As previews
and project data arrive, they fill the space already reserved for them.

### Content arrives progressively
Show project names, controls and segment timing as soon as they are available.
Load media previews as their cards come into view. Use a quiet placeholder with
the same footprint as the eventual image. A brief reveal can soften the
transition when it serves the content. Respect the Qt style’s animation setting.

### Editing stays responsive
Scrolling, zooming, selecting and scrubbing remain responsive during
background work. Keep file reads, media decoding and worker waits out of paint
handlers. Reuse scaled previews and limit drawing to what needs repainting.

### Work in progress is visible
Show meaningful job state in **Background tasks** or **Render Queue** so
directors can see that work is advancing. Group pending and running renders
under one entry in the desktop notification panel using the platform’s
notification mechanisms. When the queue drains, show one summary. Keep
individual progress and error details available in **Render Queue**.

### UI Deisgn principles
- [X] Avoid boring looking ui elements or clunky text only buttons. Keep the app cool and professional and clean looking.
- [X] Use Icons in buttons when approperate
- [X] Add hotkey bindings when approperate
- [X] If a disign mockup is ambigious. Ask for clarification or remove the bad element.
- [X] Use shimmers, fades, cross desoves, and morphing gemorty when approperate.
- [X] Flash borders to get the users attention when approperate.
- [X] Make use of the animation banners and offer quick solutions by clicking a button in the banner when apperpeate.
- Keep ui animation code in a bispoke nonblocking performant animation system.
- [X] Utalize attractive animations when approperate. Generate them with the proper image skill if they are missing.
- [X] No jarring UI changes. Smothly larp and transition moving elements.
- [X] Are UI elements DPI aware?
- [X] Are they in the proper section of the app?

### Do not break UI funalitiy.
- [X] Are buttons no longer working?
- [X] Did you break drag and drop support?
- [X] Are you breaking a previous feature?

### Results respect the current workspace
Apply asynchronous results only to the project and card that requested them
while that request is still current. Switching projects or closing a panel
should feel immediate. If a preview is unavailable, keep the placeholder
stable. If a job fails, make the next available action clear.

### Notification UI
Are you using the all thhe OS native notification controls effetivly?
Are you making use of artwork as well. And presenting helpfull information to the user in a attractive manner?
Is the notification usefull or unsessary and distracting?

### End-of-turn review
Before ending each turn, review the work against the design principles that
apply. Correct any mismatch you find or state what remains and why. This
review is the only required recurring check in this guide.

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

### Custom dialog headers

Use Edit System Instruction as a visual reference for new custom dialogs.
Keep one draggable header with the dialog icon, title, short context line
and an accessible close button. Avoid duplicate system chrome. Preserve
keyboard dismissal, resizing and reachable footer actions on small screens.
Show previews during UI work so layout issues can be caught before delivery.

Use `DirectorDialog` in `director_dialog.py` for new editor dialogs.
Place controls in `body` and register actions through `footer_button`.
Keep primary actions on the right and destructive actions on the left.
Use `separate_status=True` for crowded footers. The header supports
independent `minimize` and `maximize` options.
Use the shared thumb-only scrollbars without arrow buttons.
Use `add_tool_rail(row, handler)` for the optional editor rail. Register exclusive tools with `add_tool` and separate bottom actions with `add_action`. Edit Image and Crop share this component.

Use `DirectorDialog.add_top_rail(title, detail)` for optional context and
command buttons. Use `add_right_flyout(row, title)` for a scrollable controls
panel. Populate its `body` layout. The shared toggle lives on the top rail
when present and in the dialog header otherwise.

Keep the shared dialog's rounded corners transparent. Check the grip against
a contrasting background and keep it inside the frame. Respect disabled
desktop shadows. Maximize without a shadow, resize grip or rounded gaps.

Use the controls in `director_controls.py` for editor surfaces.
Set `content_padding=24` on crop dialogs so the tool rail, canvas and
guide controls share a uniform inset. Keep crop handles clear of the
dimension label at every window size. Use `ActionButton` for dialog
actions, including actions inside the content area. Reserve its compact
size for inline actions such as Insert and Browse. Use `DirectorComboBox`
for pickers and `SegmentedViewSwitch` for mutually exclusive view modes.

### Project organization

Keep working files loose inside the named group directory. Use the timeline
number for unnamed groups. Keep each successful generation under that group's
Runs directory and recoverable unfinished attempts under Incomplete Jobs.
Preserve independent historical inputs when replacing a working file. Use
physical files and directories. Never create alias directories.

Show progress during verification, moves and indexing. Keep the saved report
available in Background tasks. Distinguish waiting for jobs, paused, needs
attention and complete, including when there are no running tasks.

Each timeline group owns its Runs directory. Save a group-only snapshot for
every group on project save. A queued batch still renders individual groups.
Keep project-wide history bookkeeping outside the runs. Place nested
collections under projects/collections, and use projects/archives as the
base only for the existing Archived flag. A confirmed merge moves source
runs under matching master groups and preserves the master timeline.
