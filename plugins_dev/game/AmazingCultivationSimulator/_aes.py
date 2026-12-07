"""Small AES-128/CBC implementation for ACS's legacy configuration format.

Only the standard library is used so packaged plugins need no extra runtime.
This implements the game's existing format, not a general encryption API.
"""


def _mul(a: int, b: int) -> int:
    result = 0
    while b:
        if b & 1:
            result ^= a
        a = ((a << 1) ^ (0x11B if a & 0x80 else 0)) & 255
        b >>= 1
    return result


def _sbox(value: int) -> int:
    inverse = 0
    if value:
        inverse = 1
        for _ in range(254):
            inverse = _mul(inverse, value)
    result = inverse ^ 0x63
    for shift in range(1, 5):
        result ^= ((inverse << shift) | (inverse >> (8 - shift))) & 255
    return result


_SBOX = tuple(_sbox(i) for i in range(256))
_INVERSE_SBOX = tuple(_SBOX.index(i) for i in range(256))
_MIX = ((2, 3, 1, 1), (1, 2, 3, 1), (1, 1, 2, 3), (3, 1, 1, 2))
_INVERSE_MIX = ((14, 11, 13, 9), (9, 14, 11, 13),
                (13, 9, 14, 11), (11, 13, 9, 14))
_PRODUCTS = {factor: tuple(_mul(factor, i) for i in range(256))
             for factor in (1, 2, 3, 9, 11, 13, 14)}


class AES128:
    def __init__(self, key: bytes):
        if len(key) != 16:
            raise ValueError("AES-128 requires a 16-byte key")
        expanded = list(key)
        rcon = 1
        while len(expanded) < 176:
            word = expanded[-4:]
            if len(expanded) % 16 == 0:
                word = [_SBOX[x] for x in word[1:] + word[:1]]
                word[0] ^= rcon
                rcon = _mul(rcon, 2)
            for x in word:
                expanded.append(expanded[-16] ^ x)
        self._keys = [expanded[i:i + 16] for i in range(0, 176, 16)]

    def _add_key(self, state, round_index):
        state[:] = [a ^ b for a, b in zip(state, self._keys[round_index])]

    @staticmethod
    def _shift_rows(state, inverse=False):
        original = state[:]
        for row in range(4):
            for column in range(4):
                source = (column - row if inverse else column + row) % 4
                state[4 * column + row] = original[4 * source + row]

    @staticmethod
    def _mix_columns(state, inverse=False):
        matrix = _INVERSE_MIX if inverse else _MIX
        for offset in range(0, 16, 4):
            column = state[offset:offset + 4]
            for row, factors in enumerate(matrix):
                state[offset + row] = (_PRODUCTS[factors[0]][column[0]] ^
                                       _PRODUCTS[factors[1]][column[1]] ^
                                       _PRODUCTS[factors[2]][column[2]] ^
                                       _PRODUCTS[factors[3]][column[3]])

    def encrypt_block(self, block: bytes) -> bytes:
        if len(block) != 16:
            raise ValueError("AES blocks must contain 16 bytes")
        state = list(block)
        self._add_key(state, 0)
        for round_index in range(1, 11):
            state[:] = [_SBOX[x] for x in state]
            self._shift_rows(state)
            if round_index != 10:
                self._mix_columns(state)
            self._add_key(state, round_index)
        return bytes(state)

    def decrypt_block(self, block: bytes) -> bytes:
        if len(block) != 16:
            raise ValueError("AES blocks must contain 16 bytes")
        state = list(block)
        self._add_key(state, 10)
        for round_index in range(9, -1, -1):
            self._shift_rows(state, inverse=True)
            state[:] = [_INVERSE_SBOX[x] for x in state]
            self._add_key(state, round_index)
            if round_index:
                self._mix_columns(state, inverse=True)
        return bytes(state)

    def cbc(self, data: bytes, iv: bytes, *, decrypt=False) -> bytes:
        if len(iv) != 16 or len(data) % 16:
            raise ValueError("Invalid AES-CBC IV or data length")
        output = bytearray()
        previous = iv
        for offset in range(0, len(data), 16):
            block = data[offset:offset + 16]
            if decrypt:
                output.extend(a ^ b for a, b in zip(self.decrypt_block(block), previous))
                previous = block
            else:
                previous = self.encrypt_block(bytes(a ^ b for a, b in zip(block, previous)))
                output.extend(previous)
        return bytes(output)
