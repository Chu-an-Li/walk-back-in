"""把后台的中文提示换成英文。

程序里只写中文，换成英文只在发给网页的最后一步做，所以存在硬盘上的内容和语言无关。
每行左边是中文，右边是英文，{} 是中间会变的内容（名字、数字），两边的个数要一样多。
tests/test_language.py 会检查有没有漏掉的句子。
"""

import re
from contextvars import ContextVar

from fastapi.responses import JSONResponse

ENGLISH = {
    # 检查模型
    "这不是 GLB 文件。如果是 .blend，请先从 Blender 导出 GLB。": "This is not a GLB file. If it is a .blend, export a GLB from Blender first.",
    "这个 GLB 是第 {} 版格式，程序只支持第 2 版。": "This GLB uses format version {}. Only version 2 is supported.",
    "GLB 文件不完整，可能没有复制完或导出中断了。": "The GLB file is incomplete. Copying or exporting may have been interrupted.",
    "GLB 文件开头损坏，读不出物体列表。": "The start of the GLB file is damaged, so its objects can't be read.",
    "GLB 文件里的物体列表损坏，读不出来。": "The list of objects in the GLB file is damaged and can't be read.",
    "模型的层级关系有循环，无法打开。": "The object hierarchy of the model contains a loop, so it can't be opened.",
    "GLB 文件内容有缺失，无法读出物体。请重新导出一次。": "Parts of the GLB file are missing, so its objects can't be read. Please export it again.",
    "模型用了网页打不开的功能：{}。导出时请关掉它。": "The model uses features that can't be opened here: {}. Please turn them off when exporting.",
    "模型数据放在另外的文件里。请导出成单个 .glb 文件。": "The model data is stored in separate files. Please export a single .glb file.",
    "模型里没有任何可以看见的物体。": "There are no visible objects in the model.",
    "整个模型最长只有 {} 米，可能太小，请检查导出单位。": "The longest side of the model is only {} m. That may be too small. Please check the export units.",
    "整个模型长达 {} 米，可能太大，请检查导出单位。": "The model is {} m long. That may be too large. Please check the export units.",
    "模型里只有 {} 个独立物体，场景可能连成一块了。建议把记忆放在“点”上。": "Separate objects in the model: only {}. The scene may be joined into one piece. It is better to place memories at points.",
    "模型有 {} 个三角面，网页可能会卡。": "The model has {} triangles. It may run slowly.",
    "模型有 {} 个物体，网页可能会卡。": "The model has {} objects. It may run slowly.",
    "文件有 {} MB，打开会比较慢。": "The file is {} MB, so it will take a while to open.",
    "有 {} 张贴图不在 GLB 里，会显示不出来。": "Images missing from the GLB: {}. They won't be shown.",
    "有 {} 个 ID 被多个物体共用。请用 Blender 脚本检查。": "IDs shared by more than one object: {}. Please check them with the Blender add-on.",
    # 更新模型
    "{} 读不懂，可能改错了。这次没有更新模型。": "{} can't be read. It may have been edited incorrectly. The model was not updated.",
    "编号一样": "same ID",
    "编号一样，但形状差很多": "same ID, but a very different shape",
    "新模型里有 {} 个物体用了同一个编号": "{} objects in the new model share this ID",
    "旧模型里有几个物体用了同一个编号": "several objects in the old model shared this ID",
    "新模型里没有它的编号": "its ID isn't in the new model",
    "没有像它的物体": "nothing similar was found",
    "最像的那个，分数也不够高": "even the closest match doesn't score high enough",
    "有几个物体差不多像": "several objects are about equally similar",
    "旧模型里还有别的物体也很像它": "another object in the old model looks very much like it",
    "位置不清楚": "position unknown",
    "就在原来的位置": "in the same spot",
    "离原来的位置 {} 米": "{} m from the old spot",
    "离原来的位置 {} 厘米": "{} cm from the old spot",
    "位置没变": "hasn't moved",
    "移动了 {} 米": "moved {} m",
    "移动了 {} 厘米": "moved {} cm",
    "名称一样": "same name",
    "名称差不多": "similar name",
    "名称不同": "different name",
    "形状和材质一样": "same shape and material",
    "形状和材质差不多": "similar shape and material",
    "形状或材质变了": "shape or material changed",
    "周围的东西没变": "same surroundings",
    "周围的东西差不多": "similar surroundings",
    "周围的东西变了": "surroundings changed",
    "周围的东西变了很多": "the surroundings changed a lot",
    "没有名字的物体": "Unnamed object",
    "原来挨着的“{}”找不到，或拿不准是哪个": "“{}”, which it was next to, can't be found or isn't certain",
    "原来挨着的“{}”移动了 {} 米": "“{}”, which it was next to, moved {} m",
    "原来挨着的“{}”移动了 {} 厘米": "“{}”, which it was next to, moved {} cm",
    "原来挨着的“{}”位置没变": "“{}”, which it was next to, hasn't moved",
    "原来挨着的“{}”位置不清楚": "the position of “{}”, which it was next to, is unknown",
    "坐标没变": "same coordinates",
    "有两个旧物体都像同一个新物体": "two old objects both match the same new object",
    "上次更新时就没对上，请看一下": "it was already unmatched after the last update, please check",
    "新模型里没有像它的物体": "nothing similar was found in the new model",
    "上次更新时就没确认，请看一下": "it wasn't confirmed after the last update, please check",
    # 读写硬盘
    "这台电脑上没有能打开文件夹的程序。文件夹在：{}": "This computer has no program for opening folders. The folder is: {}",
    "只能从本机打开。": "This can only be opened from this computer.",
    "读写硬盘时出错，这次没有保存成功：{}": "Couldn't read or write the disk, so nothing was saved this time: {}",
    "有一个源流的文件夹也叫“{}”。请关掉程序，给那个文件夹改个名字。": "The folder of one dwelling is also called “{}”. Please close the program and rename that folder.",
    "“{}”和“{}”两个文件夹里都有记忆，分不清该用哪个，先停下了，什么都没有改。请关掉程序，把不用的那个移到别处。": "Both folders “{}” and “{}” hold memories, and it isn't clear which one to use. Nothing was changed. Please close the program and move the one you don't need somewhere else.",
    "“{}”和记忆海里的同名文件不一样，先停下了，什么都没有改。": "“{}” differs from the file with the same name in the Memory Sea. Nothing was changed.",
    "{} 读不出来，可能损坏了。程序没有改动它；可以从旁边的 backup 文件夹找回上一份。": "{} can't be read and may be damaged. It was not changed. You can recover the previous copy from the backup folder next to it.",
    "源流文件内容不完整。": "The files of this dwelling are incomplete.",
    "读不出来的旧记录": "old records that can't be read",
    # 网页发来的内容不对
    "网页发来的内容读不懂，请刷新后再试。": "The request couldn't be understood. Please reload the page and try again.",
    "{}不对。": "Not valid: {}.",
    "{}太长了，最多 {} 个字。": "Too long: {}. The limit is {} characters.",
    "找不到{}，请刷新网页。": "Can't find {}. Please reload the page.",
    "出现方式不对。": "The way of appearing is not valid.",
    "出现方式里的开关不对。": "A switch in the way of appearing is not valid.",
    "站立的位置不对。": "The standing position is not valid.",
    "位置类型不对。": "The type of place is not valid.",
    "文件列表不对。": "The list of files is not valid.",
    "顺序不对。": "The order is not valid.",
    "保留的时间不对。": "The time to keep things is not valid.",
    "坐标": "coordinates",
    "距离": "distance",
    "时间": "time",
    "方向": "direction",
    "区域大小": "size of the area",
    "名字": "name",
    "标题": "title",
    "文字": "text",
    "源流名称": "name of the dwelling",
    "位置名称": "name of the place",
    "源流": "the dwelling",
    "这个位置": "this place",
    "这条记忆": "this memory",
    "这一版": "this version",
    "现在的模型": "the current model",
    "上一版模型": "the previous model",
    # 源流
    "找不到这个源流。": "Can't find this dwelling.",
    "这是 Blender 文件，请先在 Blender 里用追洄插件“导出给网页”。": "This is a Blender file. Please use “Export for the web” in the Walk Back In add-on in Blender first.",
    "只能上传 .glb 文件。": "Only .glb files can be used.",
    "请给源流起个名字。": "Please give the dwelling a name.",
    "名字不能空着。": "The name can't be empty.",
    "找不到这个模型文件。": "Can't find this model file.",
    "这个源流已经删除。可以在首页最下面找回。": "This dwelling was deleted. You can restore it at the bottom of the home page.",
    "这和现在用的是同一个文件，不用更新。改了模型之后，要在 Blender 里重新“导出给网页”。": "This is the same file as the one in use, so there is nothing to update. After changing the model, use “Export for the web” in Blender again.",
    "模型刚刚换过了，请刷新后再试。": "The model was just changed. Please reload the page and try again.",
    "模型已经换了版本，请刷新网页后重新选位置。": "The model has changed. Please reload the page and choose the place again.",
    "你选的": "chosen by you",
    "你选了留在原来的坐标": "you chose to keep the old coordinates",
    "模型里找不到选中的物体，请重新选。": "The chosen object isn't in the model. Please choose again.",
    "有源流的文件读不出来，没法确认它是不是也在用这些记忆。请先选“保留全部专属记忆”。": "The files of some dwelling can't be read, so it isn't clear whether it uses these memories too. For now, please choose to keep all of the memories.",
    "选中的记忆刚刚有变化，这次什么都没有删。请刷新后再选。": "The chosen memories just changed, so nothing was deleted. Please reload the page and choose again.",
    # 记忆
    "“{}”的格式不支持。图片请用 JPG/PNG，声音用 MP3，视频用 MP4。": "The format of “{}” isn't supported. Please use JPG or PNG for images, MP3 for sound and MP4 for video.",
    "“{}”是空文件。": "“{}” is an empty file.",
    "没有选好位置。": "No place was chosen.",
    "还没有写内容，也没有选文件。": "There is no text and no file yet.",
    "这条记忆已经删除。请先在记忆海里找回它。": "This memory was deleted. Please restore it in the Memory Sea first.",
    "这条记忆已经放在这里了。": "This memory is already here.",
    "这条记忆在别的窗口里改过了，这次没有保存。请刷新后再改。": "This memory was changed in another window, so it wasn't saved this time. Please reload the page and edit it again.",
    "内容全空了。如果不要这条记忆，请用“删除”。": "Everything is empty. If you don't want this memory, please use “Delete”.",
    "这个光球里的记忆刚刚有变化，请刷新后再排。": "The memories in this light just changed. Please reload the page and sort them again.",
    "找不到这个文件。": "Can't find this file.",
    "这里的“{}”": "“{}” here",
    "“{}”（已删除）": "“{}” (deleted)",
    "一片区域": "An area",
    "一个点": "A point",
}

PATTERNS = [(re.compile("(.+?)".join(map(re.escape, zh.split("{}"))), re.S), en) for zh, en in ENGLISH.items() if "{}" in zh]
# 只翻译这几项里的字，用户自己写的标题、文字和名字绝不碰
SENTENCES = {"error", "reasons", "warnings", "strange", "elsewhere"}
DEFAULTS = {"没有名字的物体", "一片区域", "一个点"}  # 用户没起名字时，程序填进 name 和 label 的

use_english = ContextVar("use_english", default=False)


def english(text):
    if text in ENGLISH:
        return ENGLISH[text]
    for pattern, sentence in PATTERNS:
        if found := pattern.fullmatch(text):
            parts = iter(ENGLISH.get(part, part.replace("、", ", ")) for part in found.groups())
            return re.sub(r"\{\}", lambda _: next(parts), sentence)
    return text


def translate(data, key=None):
    if isinstance(data, dict):
        return {k: translate(v, k) for k, v in data.items()}
    if isinstance(data, list):
        return [translate(v, key) for v in data]
    if isinstance(data, str) and (key in SENTENCES or (key in ("name", "label") and data in DEFAULTS)):
        return english(data)
    return data


class Reply(JSONResponse):
    """发给网页的内容。网页用英文时，在这里换成英文。"""

    def render(self, content):
        return super().render(translate(content) if use_english.get() else content)
