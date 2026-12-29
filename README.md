# 追洄 · Walk Back In

[中文说明](使用说明.md)

Walk through a 3D model of a place you remember, and leave memories in it. Put text, photos, sound or video on a desk, by a window, or at any point in the air. When you come back and walk close, they appear.

![A classroom with small lights on the desks and one memory appearing](docs/screenshot-en.jpg)

- Runs only on your own computer. No account, no cloud, no AI. It works offline once installed.
- Your memories are plain folders and readable JSON files.
- When you change the model, the memories follow. Anything uncertain is left for you to decide.
- The interface is in English and Chinese. Switch at the top right of the home page.

## Which models work
- The app uses 3D models in **`.glb`** format. Most modelling software can export it, or its files can be converted.
- **If you plan to keep changing your model, we recommend Blender.** A Blender add-on is included that numbers the objects and converts the model to `.glb`. When you switch to a new version, memories use these IDs to find their objects again.
- If the model won't change any more, you don't need IDs. Just add the file.

See [Step 3](#step-3-bring-in-your-own-model) for how to do it.

## Two words
- **Dwelling**: a place you can walk into, such as your primary school. Each dwelling has one 3D model.
- **Memory Sea**: where all your memories are, whichever dwelling they are placed in.

## Step 1: Install and start
You need a recent browser and [Python](https://www.python.org/downloads/) 3.11 or newer. On this page, click **Code > Download ZIP** and unpack it.

**Windows** (when installing Python, tick “Add python.exe to PATH”)

1. Connect to the internet and double-click `install.bat` once. Wait until it says OK. Everything is installed inside this folder.
2. Double-click `start.bat`.

**Mac and Linux**

1. Connect to the internet and open Terminal. Type `sh` and a space, drag `install.sh` into the Terminal window and press Enter. Wait until it says OK.
2. Run `start.sh` in the same way.

The page opens by itself at http://127.0.0.1:8777/. Keep the black window (Terminal) open while you use the app, and close it when you are done. From then on you only need the start step.

## Step 2: Practise with the small classroom
1. On the home page click “New dwelling”, give it a name, choose `examples/classroom_v1.glb`, then click “Walk in”.
2. Walk with W A S D. Hold the mouse button and drag to look around. Press F to fly, which also takes you through walls if you get stuck.
3. Click a desk, choose “Place on this object”, write something, add images, sound or video if you like, and save.
4. A light appears on the desk. Click it to open the memory.

![After clicking a desk, the choices for placing a memory appear on the right](docs/place-en.jpg)

To place a memory somewhere other than on an object, click the floor and choose “Place at this point or area”. To leave it in the air, use “Place where I stand” at the top. Walk to a spot you like and click “Start from here” to begin there every time.

## Step 3: Bring in your own model
The app opens `.glb` files. If you use Blender, export with the add-on included here, so that memories can find their objects again after you change the model.

**Install the add-on once**: in Blender, Edit > Preferences > Add-ons > small arrow at the top right > Install from Disk, then choose `blender_addon/walk_back_in_ids.py`. It needs Blender 4.2 or newer and was tested with 5.3. Its language follows Blender and can be changed in the add-on's preferences.

**Each time you export**: press N in the 3D view and open “Walk Back In”.

1. Click “Number objects”, then press Ctrl+S. This only writes IDs. Shapes and materials stay the same.
2. Click “Export for the web”. This writes `name_web.glb` next to the `.blend`.
3. On the home page, create a new dwelling with that `.glb`.

The IDs are stored in your `.blend`, so keep working on that same file. If a script generates it, generating it again loses the IDs, so number the objects once the model has settled. The `.glb` is only for the app. Don't keep modelling in it, because glass and patterns are simplified there.

**Using other modelling software**: the numbering add-on only supports Blender for now. A `.glb` from other software works too. Without IDs, objects are recognised by name, shape, material and position when you update the model, so you will have to confirm more places. There are two ways to have IDs:

- **Write your own plug-in** that puts the IDs into the `.glb` when exporting.
- **Number the objects while modelling**. For example, if a script generates your model, let the script give each object a fixed ID.

The ID belongs in the `extras` of each object (a node with a `mesh`) in the `.glb`, under the name `palace_id`:

```json
{ "name": "Desk", "mesh": 0, "extras": { "palace_id": "desk-01" } }
```

- An ID is any text in quotes (a plain number is ignored), but it must be different for each object. A copied object needs a new one.
- Never change it afterwards. The same object keeps the same ID when it is renamed, moved or exported again.
- Some software drops `extras` when exporting. After adding the model, click an object: if it says “no ID”, the ID did not come through.

If your software can't write `extras`, give each object a name of its own and don't change it later. That makes objects easier to recognise.

## Step 4: Let memories appear
Click “How memories appear” at the top and choose one way for the whole dwelling:

- **Appear when I come near**: you set the distance
- **Appear when I look for a while**: point the small dot in the middle of the screen at it; you set the time
- **Show only a light**: click the light to open it
- **Hide completely**: you can only find it in “Memories”

To make one memory different, open it, click “Edit”, turn off “Same as the whole dwelling” and set it there.

When one light holds several memories, click “Order and appearance” under its name to sort them, or to use one setting for all of them.

Memories don't appear through walls. If you close one with ✕, it appears again after you walk away and come back. Automatic sound and video is off by default.

## When you change the model
Number, save and export again in Blender. Then on the home page click “⋯” on the dwelling, choose **Update model** and pick the new `.glb`. You then see everything that changed:

- **Matched**: the memory has moved with its object. Click “Change” if it is wrong.
- **Please review**: uncertain. The memory stays where it was with a fainter light. Click “Choose a place” and pick one of the suggestions, or click a spot yourself. There is no hurry, “To review” at the top opens this list again.
- **Not found**: probably deleted in the new model. The memory stays where it was and can still be opened.
- Points in the air keep their coordinates. You are asked only if what was next to them has moved.

![When it is uncertain, a few possible objects are listed and shown in orange](docs/update-en.jpg)

You can undo the whole update, and switch forward again. Only the current model and the one before it are kept. The memories themselves and other dwellings are never touched.

To practise, update the small classroom to `examples/classroom_v2.glb`. Some desks have moved, been renamed, deleted or copied.

## Memory Sea
It is at the top of the home page.

- **Save now, place later**: click “Add a memory”, or drop photos, sound and video onto the page. Then walk into a dwelling, click a place and choose “From the Memory Sea”.
- **One memory in several dwellings**: the content is shared, so a change shows everywhere. The place and the way it appears are set separately in each.
- **Remove from here**: only takes it out of this place. The memory stays in the Memory Sea.
- **Delete everywhere**, which is the same as **Delete from the Memory Sea**: it disappears from all dwellings.
- **History**: each memory keeps how it looked before its last 5 changes, and you can restore any of them.

## If you deleted something by mistake
- Restore a memory at the bottom of the Memory Sea. It goes back to where it was.
- Restore a dwelling at the bottom of the home page. When you delete a dwelling, you are asked whether to delete the memories used only there.

Both are kept for 1 month by default, and are then really erased from the disk. At the bottom of the Memory Sea you can choose 5 days, 1 week, 2 weeks or 1 month.

## Back up
Close the app and copy the whole `dwellings` folder somewhere else. Don't copy just one dwelling, because the content of all memories is in the `记忆海` (Memory Sea) folder. Folder names are the same in both languages.

To move to another computer, install the app there and put your copy of `dwellings` in.

## If something goes wrong
- **Installing fails**: usually Python is missing. On Windows, “Add python.exe to PATH” must be ticked as well. On Ubuntu you may also need `sudo apt install python3-venv`.
- **Can't reach the program**: the black window was closed. Start the app again.
- **The model is far too big or small**: check the export units. 1 unit should be 1 metre.
- **Updating the app**: back up `dwellings` first, replace the old files with the new version, then install again. Install the Blender add-on again too.

## For developers
The backend is Python with FastAPI, the page is TypeScript with three.js. Comments in the code are in Chinese.

**Where files are** (all in `dwellings`, which is never part of this repository; if you fork the project, keep it that way)

- `记忆海/memories.json`: titles and text of all memories; `记忆海/media`: the original images, sound and video
- One folder for each dwelling: `places.json` says which memory is where, `models` holds the current model and the one before it
- `backup`: the JSON files before each of the last 5 changes

**Common changes**

- Colours: `:root` at the top of `frontend/src/style.css`
- Page texts: written as `t("中文", "English")`. English for backend messages is in `backend/language.py`
- When memories appear: `frontend/src/trigger.ts`
- Matching after a model update: `backend/matching.py`, with weights and thresholds in `backend/matching.json`:

| Key | Meaning |
| --- | --- |
| 权重 | weights: 名称和层级 name and hierarchy, 形状和材质 shape and material, 位置 position, 周围物体 surroundings |
| 自动保留_最低分 | lowest score for an automatic match |
| 自动保留_领先第二名 | how far it must be ahead of the second best |
| 候选_最低分, 候选_最多几个 | lowest score and largest number of suggestions |
| 形状矛盾_比例 | how different a shape may be when the ID is the same |
| 空间点_周围几米, 空间点_最少几成没变 | for points: how far to look around, and what share must be unchanged |
| 空间点_旁边物体挪了几米 | for points: how far a neighbouring object may move before you are asked |

After changing the page, run `npm run build` in `frontend`.

**Tests**: `.venv\Scripts\python -m pytest tests` (`.venv/bin/python` on Mac and Linux), and `npm test` in `frontend`. The Blender tests are skipped if Blender isn't found.

## Licence
[MIT](LICENSE). Free to use and change, as long as the copyright notice is kept.
