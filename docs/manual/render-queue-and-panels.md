# Render in order and arrange your panels

![The render queue beside the timeline and project browser](images/render-queue-workspace.png)

## Find a group and choose a sampling preview

Click the body of a video job to open its project and scroll to the corresponding timeline group. A bright cyan outline marks the working segment inside the group.

![TinyVAE default above the queue and the T button on a MiniMax job](images/director-queue-402.png)

In **Settings → Local models → Video · H3**, download TinyVAE or choose a compatible H3 checkpoint. Save the settings on the machine doing the rendering. In **Render Queue**, **TinyVAE** sets the default for new jobs. Click **T** beside the destination badge in a MiniMax tile’s top row to change just that job. Cyan indicates enabled. You can switch during local sampling and the change takes effect on a subsequent step. For remote jobs, choose before dispatch. The render player loops the latest TinyVAE movie between steps. Hiding the player pauses the movie. Showing it resumes playback.

Turning it off restores the configured live latent or periodic denoised preview. The full video VAE still decodes the final movie.

## Queue local and cloud renders

Start a local video from **Video Preview → Generate locally**. Generate artwork from a timeline segment, a model's approved artwork request, or **Instructions & Effects → New → Generate thumbnail**. Director adds these image and video requests to the same **Render Queue**, including local Flux, local H3, Gemini image and OpenAI image requests.

One render runs at a time, in submission order. You can keep editing and switch projects while the queue works. Each request keeps the prompt, model settings, reference media and output size it had when submitted. Images return to the original project's segment; an edited or replaced target is preserved. Saved projects retain generated videos as their preview attachment.

The last local model stays loaded between jobs, including while the queue is empty or paused. A different model or loading configuration replaces it. Active cancellation, a failed engine, memory recovery, or closing Director releases it. Each job uses its own prompt, voice and reference conditioning.

Open **Render Queue** from its icon on the right rail. Select a job to see its model, dimensions, state and available progress. A failed job keeps its error in the selected-render details.

![Render queue cards with space between source labels and the scrollbar](images/render-queue-panel.png)

Open your desktop notification panel to see Director’s grouped render status. The **Render queue** entry shows the number of running and waiting jobs. When the queue drains, one summary lists the completed, failed and cancelled jobs. Open Director’s **Render Queue** for each job’s progress and error details.

## Read the thumbnail indicators

The **chip** means a local render; the **cloud** means a cloud image service. The queue also spells out **Local** or **Cloud**. A cyan progress icon marks **Rendering**; an amber clock marks **Waiting**, followed by its queue position.

Project cover images show an animated spinner while their jobs are waiting or rendering, with a small source icon and a state badge. These temporary indicators do not change the project's saved status, tags or card color. If a project has several jobs, its active render takes precedence on the cover; the queue lists every job separately.

With **Render Queue** open, **Render Now** on a group header brings its tile into view, pulses the border twice, then scrolls it toward the top. The motion follows the desktop’s animation setting.

## Pause or cancel

**Pause queue** holds waiting jobs while the active render continues. Choose **Resume queue** to continue. Select a job and choose **Cancel selected** to remove a waiting request or request cancellation of an active render. Active jobs show **Cancelling** until their worker finishes. A cloud request already in progress may need to return before cancellation completes; its result will not replace the segment.

The queue belongs to the current app session. Closing Director cancels waiting jobs and requests cancellation of the active render while finishing project saves. Completed media and saved project edits remain available.

## Group, tab and collapse panels

Choose a panel from the tabs at the top of its group. Drag a tab to reorder it, or choose **Panel options → Group with** to put it beside another panel as a tab. Groups can stack in the same column. Use the tab bar's arrows to reach more tabs when space is tight.

![Projects, Effects Library and Media Catalog in a top tab bar, with two stacked panel groups on the right](images/dock-tabs-expanded.png)

Click an outer icon to open its panel. Click the active icon again, or use the double arrow on the icon rail or panel heading, to collapse the column to icons. Expand it with the rail's double arrow or a panel icon. The groups reopen with their previous tabs, selections and column width. **Projects**, **Effects Library** and **Media Catalog** start on the left; references, previews, files, properties, the queue and AI activity start on the right.

![Both panel columns collapsed into icon rails, leaving the timeline and prompt editor expanded](images/dock-tabs-collapsed.png)

Drag a panel heading to reposition it. Use the heading's menu for docking locations, floating options, and **Close panel**. Closing a panel removes its tab; you can reopen it from its icon. Effects Library retains its sizing controls under **Panel sizing and options**. A workspace without Reference Media hides that panel and its icon; returning to a supported workspace restores it if it was open.

The default layout has left, middle and right columns, with Timeline in the middle and Segment Prompt beneath it. These are starting positions: every panel, including Timeline, can move to any dock edge. Choosing a docking location from a panel's menu joins an open group at that edge; when no group is open there, it creates a separate dock. Drag headings to arrange panels above or below one another, or float a tab group together.

The integrated header keeps file commands and window controls beside the centered project title, with workspace, preview, output-size and provider tools on the next row. Drag empty header space to move the window; double-click to maximize or restore. The timing overview stays beneath the timeline.

**Continue:** [Local generation](local-generation-and-setup.md) · [Project browser](performance-and-properties.md) · [Complete feature guide](usage.md)

### Render hosts across routers

In **Settings → Render hosts**, add a friendly name, IP address and TCP port for each machine. The default render port is **48765**; restart Director after changing the listening port. Both machines must run this version, and the entered port must be reachable across your private routed network or VPN.

Saved hosts are checked in the background every 15 seconds. Only reachable hosts appear in the destination picker; offline addresses remain saved in Settings. Friendly names are used in the picker and new render jobs. Each job retains its own endpoint, so resume reconnects to that IP and port and refreshes the session even if discovery is unavailable or you later edit the saved host list.

Scan the QR code in the upper-right of Video Preview, its fullscreen window, or the live cast page to open the current session on a phone. The phone must be able to reach the computer on the network. The session link follows the live preview across queued jobs and lasts until the app closes.

Right-click a Media Catalog image and choose **Edit Image…** to open the Flux editor with crop, mask and reference controls. The queued result is added to the same folder while the original remains available.

Select an image job in Render Queue to open its image or sampling preview in **Image Generation**. Video jobs open **Video Preview**.
