import io
import unittest
import zipfile
import xml.etree.ElementTree as ET
from playlist_export import write_metadata

class PlaylistMetadataTests(unittest.TestCase):
    def test_cues_and_order(self):
        for include in (True, False):
            buf=io.BytesIO()
            with zipfile.ZipFile(buf,"w") as z:
                rows=[]
                for name in ("B.mp3","A.mp3"):
                    z.writestr("Set/"+name,b"audio")
                    rows.append(({"filename":name,"cuePoints":[{"Name":"Drop","Type":"0","Start":"12","Num":"0"}]}, "Set/"+name))
                write_metadata(z,rows,include,"playlist")
                xml=ET.fromstring(z.read("rekordbox-template.xml"))
                self.assertEqual(len(xml.findall(".//POSITION_MARK")),2 if include else 0)
                self.assertEqual(z.read("playlist.m3u8").decode().splitlines()[1:],["Set/B.mp3","Set/A.mp3"])
