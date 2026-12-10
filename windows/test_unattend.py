import unittest, xml.etree.ElementTree as E
from unattend import generate, OPTIONS
class Test(unittest.TestCase):
    def test_all(self):
        data=generate(dict.fromkeys((k for k,_ in OPTIONS),True),'Naldo'); E.fromstring(data)
        for x in [b'BypassTPMCheck',b'BypassSecureBootCheck',b'BypassRAMCheck',b'BypassNRO',b'HideOnlineAccountScreens',b'HideWirelessSetupInOOBE',b'PreventDeviceEncryption',b'Naldo',b'pt-BR',b'ProtectYourPC']: self.assertIn(x,data)
        self.assertNotIn(b'DiskConfiguration',data)
    def test_none(self): self.assertNotIn(b'Bypass',generate({}))
    def test_invalid(self):
        with self.assertRaises(ValueError): generate({'local':True},'Administrator')
if __name__=='__main__': unittest.main()
