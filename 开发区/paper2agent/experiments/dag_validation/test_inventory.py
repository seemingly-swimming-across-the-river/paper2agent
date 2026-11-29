import io
import json
from pathlib import Path
import tarfile
import tempfile
import unittest
from inventory import scan

class ArchiveTests(unittest.TestCase):
    def test_metadata_only_and_reject_paths_links(self):
        with tempfile.TemporaryDirectory() as tmp:
            archive=Path(tmp)/'fixture.tar.gz'
            with tarfile.open(archive,'w:gz') as tar:
                for name in ['reproducebench/timevae/run.py','../escape.py','/absolute.py','reproducebench/timevae/source/private.npz']:
                    item=tarfile.TarInfo(name)
                    item.size=4
                    tar.addfile(item,io.BytesIO(b'test'))
                link=tarfile.TarInfo('reproducebench/timevae/link.py')
                link.type=tarfile.SYMTYPE
                link.linkname='/etc/passwd'
                tar.addfile(link)
            output=Path(tmp)/'inventory'
            scan(archive,output)
            result=json.loads((output/'inventory.json').read_text())
            metadata=json.loads((output/'metadata.json').read_text())
            self.assertEqual(len(result['rejected_links_or_paths']),3)
            self.assertEqual(len(metadata),1)
            self.assertEqual(metadata[0]['path'],'reproducebench/timevae/run.py')
            self.assertFalse((Path(tmp)/'escape.py').exists())
