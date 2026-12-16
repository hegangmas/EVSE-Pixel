"""Reference packet encoder v1. No device I/O."""
from binascii import crc_hqx
from struct import pack

def encode(op, seq, payload=b''):
    if len(payload)>192:
        raise ValueError("payload too long")
    body=pack('<BBHH',1,op,seq,len(payload))+payload
    return b'PX'+body+pack('<H',crc_hqx(body,0xffff))
