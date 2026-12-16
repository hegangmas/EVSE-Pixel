import pytest
from shared.wire import encode

def test_golden():
    assert encode(1,1).hex()==open('shared/ping.hex').read().strip()
    assert len(encode(16,65535,bytes(192)))==202
    with pytest.raises(ValueError):
        encode(16,0,bytes(193))
