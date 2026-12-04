"""Extension -> broad category mapping. Purely descriptive (Phase 1): it says what a
file *is*, never whether it is safe to delete."""
from __future__ import annotations

_GROUPS: dict[str, str] = {
    "Videos": "mp4 mkv avi mov wmv flv webm m4v mpg mpeg",
    "Pictures": "jpg jpeg png gif bmp tif tiff webp heic raw cr2 nef svg psd",
    "Audio": "mp3 wav flac aac ogg m4a wma",
    "Documents": "pdf doc docx xls xlsx ppt pptx txt rtf odt md csv",
    "Archives": "zip rar 7z tar gz bz2 xz iso cab",
    "Applications": "exe dll msi sys com ocx lib",
    "Code": "py js ts c cpp h cs java rs go html css json xml yml yaml",
    "Disk images": "vhd vhdx vmdk img wim esd",
    "Temporary": "tmp temp bak old log dmp etl",
}
EXT_TO_CATEGORY: dict[str, str] = {
    ext: cat for cat, exts in _GROUPS.items() for ext in exts.split()
}
OTHER = "Other"
NO_EXT = "No extension"


def categorize(name: str) -> str:
    dot = name.rfind(".")
    if dot <= 0 or dot == len(name) - 1:
        return NO_EXT
    return EXT_TO_CATEGORY.get(name[dot + 1:].lower(), OTHER)
