"""A share-scoped, in-memory index. Never issue a recursive folder download."""
from collections import deque
from pathlib import Path
import shutil
import unicodedata


def normalized(text):
    return unicodedata.normalize("NFKC",text).casefold()


def parts(path):
    if not isinstance(path,str) or not path:
        return ()
    values=path.replace("\\","/").split("/")
    if any(not v.strip(" .") or ":" in v or any(ord(c)<32 for c in v) for v in values):
        return ()
    return tuple(values)


def size_of(entry):
    value=entry.get("size")
    return value if not entry.get("isDir") and type(value) is int and value>=0 else None


def estimate(entries):
    total=unknown=0
    for entry in entries:
        size=size_of(entry)
        if size is None:
            unknown+=1
        else:
            total+=size
    return total,unknown


def free_bytes(directory):
    try:
        return shutil.disk_usage(Path(directory)).free
    except (OSError,ValueError):
        return None


class Index:
    def __init__(self):
        self.pending=deque()
        self.seen=set()
        self.failures=0
        self.visited=0
        self.files=[]

    def add(self,entry,parent=()):
        if not isinstance(entry,dict):
            self.failures+=1
            return
        name=parts(entry.get("name"))
        key=entry.get("id")
        if (len(name)!=1 or type(key) not in (str,int) or not str(key).strip()
                or type(entry.get("isDir",False)) is not bool):
            self.failures+=1
            return
        directory=entry.get("isDir",False)
        identity=(directory,str(key))
        if identity in self.seen:
            return
        relative=parts(entry.get("path")) if entry.get("path") else name
        if not relative or relative[-1]!=name[0]:
            self.failures+=1
            return
        if len(relative)==1:
            relative=parent+name
        self.seen.add(identity)
        if directory:
            self.pending.append((key,relative))
            return
        path="/".join(relative)
        item=dict(entry,path=path)
        self.files.append((item,normalized(path)))

    def matches(self,query):
        words=normalized(query).split()
        return [entry for entry,label in self.files if all(word in label for word in words)]


def directory_list(entries):
    return entries is None or (isinstance(entries,list) and all(
        isinstance(e,dict) and isinstance(e.get("name"),str) and e["name"].strip()
        and type(e.get("id")) in (int,str) and str(e["id"]).strip()
        and type(e.get("isDir",False)) is bool for e in entries))


def conflict(entries):
    """Windows cannot write two files or a file and a directory to one path."""
    files, folders = set(), set()
    for entry in entries:
        key = tuple(p.rstrip(" .").casefold() for p in parts(entry.get("path")))
        if not key or key in files or key in folders:
            return True
        for end in range(1,len(key)):
            parent = key[:end]
            if parent in files:
                return True
            folders.add(parent)
        files.add(key)
    return False


def receipt(values, seen, expected):
    if not isinstance(values,list):
        return [], False
    accepted = []
    for value in values:
        key = value.get("id") if isinstance(value,dict) else None
        if type(key) not in (str,int) or not str(key).strip() or str(key) in seen:
            continue
        seen.add(str(key))
        accepted.append(value)
    return accepted, len(values)==len(accepted)==expected
