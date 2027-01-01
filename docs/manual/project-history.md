# Project history and video recovery

Right-click a group header and choose **Rename…** to give the group a title. Clear the name to return to automatic numbering. Hover over a narrow group to read the full name.

## Back up a project or restore a group

Director adds a restore point when you save or finish rendering a video. Use **Save Backup…** on a group header to name a milestone such as *First cut*.

![The Restore Backup calendar shows two revisions on the selected date](images/restore-calendar.png)

Right-click the group you want to recover. Choose **Restore Backup…**, select a highlighted day, then choose a time and click **Restore Group**. Only the clicked group changes. If that group did not exist in the selected backup, the timeline stays unchanged. Director saves the current edits first under **Before restore**. Later revisions remain available.

## Recover a project from a movie

Right-click the group containing the video and choose **Find Source Project from Output Video**. Select the matching revision in the calendar and click **Restore Group**. Director restores the source group in the clicked slot and keeps the attached video. Director can also read the project directly from a movie that still has its embedded metadata.

When dragging a Director movie into the timeline, use the highlighted header area to open a new project or drop at the insertion line to insert a group. Hold **Ctrl** over a segment to replace its media. An ordinary movie continues to work as video.

**Before sharing a rendered movie**, remember that its metadata includes prompts, editing details and local file paths. The original images remain on your computer. Re-encoding the movie in another application may remove the metadata. Use a portable project export to take the original media to another machine.

## Organize projects and collections

Director checks project folders at startup, when you open or save a project, and after library edits. Rename a collection in the library to update the matching folder and its subcollections. Only projects marked **Archived** belong under `projects/archives`. An archived project keeps the same collection layout. Restoring it returns it to its collection. Projects with active work can move once the job finishes.

```text
projects/
  collections/
    Films/
      Seaside/
        Harbor at dusk [project ID]/
          Arrival/
            Prompt.txt
            Runs/
  archives/
    collections/
      Films/
        Seaside/
          Earlier cut [project ID]/
```

## Review possible versions

Click the magnifying glass with a check mark next to the project search box. To compare a particular set, select at least two project cards, right-click and choose **Merge project histories…**.

![Project cleanup with a master and three possible versions](images/project-cleanup.png)

Pick the version to **Keep editable**. Select a row to see why it matched. Director compares names, saved images, outputs and segment IDs. A partial prompt match also needs similar group names or segment counts. Check only the versions you recognize. Save unsaved work and finish pending jobs before scanning again.

![Confirmation lists the editable master and the originals to include](images/confirm-history-merge.png)

Choose **Review merge…** and check the list before selecting **Merge histories**. Cancel leaves all projects unchanged. Director moves each selected group and its existing runs into the matching group in the master. Original project files stay under **Assets → Projects**. The master keeps its **Archived** flag and remains editable. Merged jobs appear together in Render Queue. Right-click a group in the master and use **Restore Backup…** to review earlier versions. Restoring changes only the selected group.

## Find the working files for a group

Open the project folder and look for the name on the timeline header. Unnamed groups use their displayed number, such as **Group 03**. Duplicate names get a numeric suffix. The current segment pictures, prompt, references and attached movie sit directly inside the group folder.

```text
Harbor film [project ID]/
  Project.LTXD
  Project.meta.json
  Assets/
  Sunrise/
    Segment 01.png
    Reference 01.jpg
    Prompt.txt
    Output.mp4
    Runs/
      2026-12-31_094000 [save ID]/
        Group.LTXD
        Revision.json
        Backup.txt
      2026-12-31_101510 [revision ID]/
        Group.LTXD
        Revision.json
        Backup.txt
        Job.json
        Prompt.txt
        Inputs/
        Conditioning/
        Previews/
        Outputs/
          Output.mp4
      2026-12-31_113005 - Image Edit [job ID]/
        Inputs/
        Outputs/
          image.png
    Incomplete Jobs/
```

Director creates folders as needed. A successful job keeps its submitted inputs and results together. Cancelled or interrupted attempts with useful material go under **Incomplete Jobs**. Saving a project writes a separate snapshot to **Runs** in each group. Rendering writes a run only for the group rendered. A queue batch creates an individual run for each submitted group. Project-wide media and originals used to restore earlier edits live in **Assets**.

Rename groups in Director. Use the editor to attach changed files to the timeline. If you change a working file on disk, Director saves a copy under **Assets → External edits** before refreshing it. Keep the entire project directory together, including its hidden storage index. For a self-contained copy, use Director’s export command.

## Check folder organization

Open **Background tasks** and expand **Project organization**. Choose **Open organization report…** for the saved report and paths to review. **Waiting for jobs** means Director has deferred active work. **Needs attention** means some items need review, including jobs with no confirmed owner under **Unassigned**. Both render machines need the updated app for the same folder layout.

![Background tasks with the organization summary expanded](images/group-organization.png)

On KDE, follow longer background tasks in the desktop notification panel. When organization finishes or pauses, choose **Open organization report** on the notification while Director is running. The same report is available from **Background tasks** if your desktop hides notification actions.

## Closing during folder reorganization

When you close Director, the finishing window shows the current operation. The organizer pauses at a safe boundary and resumes on the next launch. A large file can take time to finish copying or verifying.

![Closing Director while checking job backups](images/shutdown-progress.png)

## Restore an original image

Right-click an edited timeline image and choose **Restore Original Image**. Director restores the saved image on that segment and clears its crop, upscale and image-edit settings. The prompt, duration, frame role and other segments stay in place. Use **Ctrl+Z** to undo. The edited output remains in its job folder.

This action appears when the segment has a saved original. If Director cannot read it, the current image stays attached.
