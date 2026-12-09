"""The test sender must build packets QLC+ 5.3.1 accepts (E131Packetizer::checkPacket)."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
import sacn_send


def test_packet_passes_qlc_check():
    dmx = sacn_send.parse('1=255,13-15=7')
    p = sacn_send.packet(b'\x01' * 16, 3, dmx, 5)
    assert len(p) == 638
    assert p[4:16] == b'ASC-E1.17\x00\x00\x00'
    assert p[40:44] == b'\x00\x00\x00\x02'
    assert p[125] == 0
    assert (p[113] << 8) + p[114] == 3
    assert (p[123] << 8) + p[124] == 513
    assert p[126] == 255 and p[126 + 12:126 + 15] == b'\x07\x07\x07' and p[126 + 15] == 0


def test_priority_byte():
    p = sacn_send.packet(b'\x01' * 16, 1, bytearray(512), 0, 200)
    assert p[108] == 200
