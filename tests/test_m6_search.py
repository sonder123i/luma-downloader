import unittest
from link_downloader.share_index import Index,estimate,parts


def item(key,name,folder=False,size=9,**kw):
    return dict(id=key,name=name,isDir=folder,size=size,**kw)


class IndexTests(unittest.TestCase):
    def test_paths(self):
        for value in ("../a",r"a\..\b","/etc","D:/x","foo:bar","//net/a","a/.. /file","a/\0file"):
            self.assertFalse(parts(value))
        index=Index()
        index.add(item("f","a.txt",path="../a.txt"))
        index.add(item("h","b.txt",path="a.txt"))
        index.add(item("f","a.txt",path="根/目录/a.txt"))
        self.assertEqual(index.failures,2)
        self.assertEqual(index.files[0][0]["path"],"根/目录/a.txt")

    def test_duplicates_and_cycles(self):
        index=Index()
        for _ in range(3):
            index.add(item("d","子目录",True))
            index.add(item("f","ＥＰ01.MKV"),("子目录",))
        self.assertEqual(len(index.pending),1)
        self.assertEqual(len(index.files),1)
        self.assertEqual(index.matches("ep01 子目")[0]["path"],"子目录/ＥＰ01.MKV")
        self.assertEqual(index.matches("ep01 pdf"),[])

    def test_unknown(self):
        self.assertEqual(estimate([item(1,"a",True),item(2,"b",size=None),item(3,"c",size=-1),
            item(4,"d",size=0),item(5,"e",size=38)]),(38,3))
