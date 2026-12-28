# 追洄 · Walk Back In

[中文说明](使用说明.md)

Walk through a 3D model of a place you remember, and leave memories in it. Put text, photos, sound or video on a desk, by a window, or at any point in the air. When you come back and walk close, they appear.

![A classroom with small lights on the desks and one open memory](docs/screenshot-en.jpg)

- Runs only on your own computer. No account, no cloud, no AI. It works offline once installed.
- Your memories are plain folders and readable JSON files.
- When you change the model, the memories follow. Anything uncertain is left for you to decide.
- The interface is in English and Chinese. Switch at the top right of the home page.

## Install and start
You need Windows, a recent browser and [Python](https://www.python.org/downloads/) 3.11 or newer. When installing Python, tick “Add python.exe to PATH”.

1. On this page, click **Code > Download ZIP** and unpack it.
2. Double-click `install.bat` once. It needs the internet and installs everything inside this folder.
3. Double-click `start.bat`. The page opens by itself at http://127.0.0.1:8777/. Keep the black window open while you use the app, and close it when you are done.

## Try it with the small classroom
1. Create a new dwelling and choose `examples/classroom_v1.glb`. A “dwelling” is one place you can walk into.
2. Walk with W A S D. Hold the mouse button and drag to look around. Press F to fly, which also takes you through walls if you get stuck.
3. Click a desk, choose “Place on this object”, write something, add images, sound or video, and save.
4. Click the floor and choose “Place at this point or area”. To leave a memory in the air, use “Place where I stand”.
5. To try updating the model, switch to `examples/classroom_v2.glb`. Some desks have moved, been renamed, deleted or copied.

## How memories appear
“How memories appear” at the top sets the default for the whole dwelling:

- **Appear when I come near**: you set the distance
- **Appear when I look for a while**: point the small dot in the middle of the screen at it; you set the time
- **Show only a light**: click the light to open it
- **Hide completely**: you can only find it in “Memories”

To make one memory different, open it, click “Edit” and turn off “Same as the whole dwelling”.

When one light holds several memories, open it and click “Order and appearance” to sort them, or to use one setting for all of them. Memories don't appear through walls. Automatic sound and video is off by default.

## Use your own Blender model
The IDs are written into your own `.blend`, so keep working on that same file.

**Install the add-on once**: in Blender, Edit > Preferences > Add-ons > small arrow at the top right > Install from Disk, then choose `blender_addon/walk_back_in_ids.py`. It needs Blender 4.2 or newer and was tested with 5.3. Its language follows Blender and can be changed in the add-on's preferences.

**Each time**: press N in the 3D view and open “Walk Back In”.

1. Click “Number objects”, then press Ctrl+S. This only writes IDs. Shapes and materials stay the same.
2. Click “Export for the web”. This writes `name_web.glb` next to the `.blend`. Use that file in the app.
3. After changing the model, do both steps again. Old IDs stay the same, and new objects and copies get new ones. If it isn't clear which one is the original, the panel asks you.

If a script generates your `.blend`, generating it again loses the IDs. Number the objects once the model has settled, and edit that file from then on.

The `.glb` is only for the app. Don't keep modelling in it, because glass and patterns are simplified there. A GLB without IDs also works, but you will have to confirm more places when you update the model.

## Update the model
Number, save and export again, then on the home page click “⋯” on the dwelling, choose **Update model** and pick the new `.glb`. You then see everything that changed:

- **Matched**: the ID is the same, or the name, shape, position and surroundings are very similar. The memory has moved with the object. Click “Change” if it is wrong.
- **Please review**: uncertain. The memory stays where it was with a fainter light. Pick one of the suggestions or click a spot yourself.
- **Not found**: probably deleted in the new model. The memory stays where it was and can still be opened.
- Points in the air keep their coordinates. You are asked only if what was next to them has moved.

You can undo the whole update, and switch forward again. Only the current model and the one before it are kept. The memories themselves and other dwellings are never touched.

The weights and thresholds are in `backend/matching.json`, whose keys are in Chinese:

| Key | Meaning |
| --- | --- |
| 权重 | weights: 名称和层级 name and hierarchy, 形状和材质 shape and material, 位置 position, 周围物体 surroundings |
| 自动保留_最低分 | lowest score for an automatic match |
| 自动保留_领先第二名 | how far it must be ahead of the second best |
| 候选_最低分, 候选_最多几个 | lowest score and largest number of suggestions |
| 形状矛盾_比例 | how different a shape may be when the ID is the same |
| 空间点_周围几米, 空间点_最少几成没变 | for points: how far to look around, and what share must be unchanged |
| 空间点_旁边物体挪了几米 | for points: how far a neighbouring object may move before you are asked |

## Memory Library
It holds every memory from all dwellings.

- Save memories here first and place them later, or drop photos, sound and video onto the page.
- One memory can be in several dwellings. The content is shared, while its place and the way it appears are set separately in each.
- **Remove from here** only takes a memory out of one place. **Delete everywhere** and **Delete from the library** are the same thing, and can be undone at the bottom of the library.
- **History** keeps the last 5 versions of each memory.
- Deleted memories and dwellings are kept for 1 month by default and then really erased from the disk. You can choose 5 days, 1 week, 2 weeks or 1 month.

## Where your files are
Everything is in the `dwellings` folder. To back up, close the app and copy that whole folder. Folder names are the same in both languages, so you can switch at any time.

- `记忆库` (the Memory Library): `memories.json` holds titles and text, `media` holds the original images, sound and video
- One folder for each dwelling: `places.json` says which memory is where, `models` holds the current model and the one before it
- `backup`: the JSON files before each of the last 5 changes

`dwellings` is never part of this repository. If you fork the project, keep it that way.

## For developers
The backend is Python with FastAPI, the page is TypeScript with three.js. Comments in the code are in Chinese.

- Tests: `.venv\Scripts\python -m pytest tests`, and `npm test` in `frontend`. The Blender tests are skipped if Blender isn't found.
- After changing the page: `npm run build` in `frontend`.
- Page texts are written as `t("中文", "English")`. English for backend messages is in `backend/language.py`.
- All colours are at the top of `frontend/src/style.css`.
