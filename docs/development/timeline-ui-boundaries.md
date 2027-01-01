# Timeline UI boundaries

The Qt Widgets shell delegates application settings to `application_settings.py`.
`settings_design.py` owns navigation and search. The section IDs and shared
display labels live in `timeline_strings.py`. Keep saved preference names
independent of translated labels.

| Module | Responsibility |
| --- | --- |
| `hotkey_bindings.py` | Read, validate and save key sequences without importing Qt Widgets |
| `hotkey_settings.py` | Display and reset shortcut fields |
| `timeline_keys.py` | Resolve keyboard focus, shortcut overrides and action hints |
| `timeline_commands.py` | Dispatch named commands against the current selection |
| `timeline_menus.py` | Build menus for group headers, shots, authored segments and audio |
| `timeline_split.py` | Calculate the legal cut and partition authored segments and source trims |
| `timeline_groups.py` | Preserve stable group IDs and project ownership during insertion and transfer |

## Moving to Qt Quick

Keep the workspace owner as the source of selection and timing until its
replacement can represent both authored segments and projected shots. A QML
adapter can expose command IDs, labels, bindings and enablement. Do not compute
cut positions from rendered pixel widths or inferred frame counts. Use the
playback clock and protect neighboring overlaps.

A focused split check uses one group with two 3-second segments. At 2 seconds
the left group contains 2 seconds and the right contains 1 and 3 seconds.
The new join is a cut. Verify the same timing after switching views. Check
that Ctrl+Shift+S invokes the group operation only with the video timeline
focused and that the default Save All shortcut still works outside it.
