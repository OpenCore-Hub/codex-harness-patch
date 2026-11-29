"""Opaque usage reports with durable receipts; provider requests are never retried.

A receipt ID identifies one submission, not its contents. Equal independent
reports remain separate. Uncertain ACKs are queried, never blindly resubmitted.
"""
import json
import hashlib
from contextlib import contextmanager
import fcntl
import shutil
import time
import os
from pathlib import Path
import socket
import stat
import struct
import tempfile
import uuid


class UsageTransportError(RuntimeError):
    pass


class UsageUncertainError(UsageTransportError):
    def __init__(self, ticket):
        self.ticket = str(ticket)
        super().__init__('Usage result is uncertain; recover receipt ticket: ' + self.ticket)


def _read(path):
    fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    with os.fdopen(fd, 'rb') as f:
        mode = os.fstat(f.fileno())
        if not stat.S_ISREG(mode.st_mode) or mode.st_mode & 0o077:
            raise UsageTransportError('Receipt must be a private regular file')
        if mode.st_size > 4194304 + 8192:
            raise UsageTransportError('Recovery file exceeds physical byte limit')
        value = json.load(f)
        os.fsync(f.fileno())
    return value


def _sync_dir(path):
    fd = os.open(path, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


def _recover_record(record, ticket):
    """Confirm an original receipt after host restart, without any resubmission.

    Missing receipts (including expired retention) stay uncertain. This method
    never calls the provider, sends a report, or changes the usage payload.
    """
    ticket = Path(ticket)
    receipt_id = record['report_id']
    if len(receipt_id) != 32 or any(c not in '0123456789abcdef' for c in receipt_id):
        raise UsageTransportError('Invalid receipt ID')
    try:
        directory = Path(record['receipt_directory'])
        result = _read(directory / ('report-' + receipt_id + '.json'))
        if result['version'] != 2 or result['report_id'] != receipt_id or json.dumps(result['payload'],sort_keys=True,ensure_ascii=False,allow_nan=False,separators=(',', ':')) != json.dumps(record['payload'],sort_keys=True,ensure_ascii=False,allow_nan=False,separators=(',', ':')):
            raise UsageTransportError('Receipt content mismatch')
        sequence = result['sequence']
        if type(sequence) is not int or sequence < 0:
            raise UsageTransportError('Invalid receipt sequence')
        _sync_dir(directory)
        return sequence
    except (OSError, KeyError, ValueError, TypeError):
        raise UsageUncertainError(ticket) from None


def _recover_receipt(ticket):
    return _recover_record(_read(ticket), ticket)


def _confirmation_digest(record):
    # Bind the durable client acknowledgment to the full original handle.
    original = {k: v for k, v in record.items() if k != 'confirmed_record_sha256'}
    return hashlib.sha256(json.dumps(original, sort_keys=True, ensure_ascii=False, allow_nan=False, separators=(',', ':')).encode()).hexdigest()


def _confirmed_sequence(record):
    sequence = record.get('confirmed_sequence')
    if type(sequence) is not int or sequence < 0 or record.get('confirmed_record_sha256') != _confirmation_digest(record):
        return None
    return sequence


_MAX_TICKET_BYTES = 64 * 1024 * 1024
_MAX_TICKET_FILES = 1024
_MIN_FREE_BYTES = 128 * 1024 * 1024


@contextmanager
def _ticket_lock(directory):
    directory.mkdir(mode=0o700, exist_ok=True)
    mode = directory.lstat()
    if not stat.S_ISDIR(mode.st_mode) or mode.st_mode & 0o077 or mode.st_uid != os.getuid():
        raise UsageTransportError('Ticket directory must be private and owned by the caller')
    fd = os.open(directory / '.lock', os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW, 0o600)
    try:
        deadline = time.monotonic() + 2
        while True:
            try:
                fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
                break
            except BlockingIOError:
                if time.monotonic() >= deadline:
                    raise UsageTransportError('Ticket admission is busy; no report submitted') from None
                time.sleep(0.005)
        yield
    finally:
        os.close(fd)


@contextmanager
def _ticket_store(directory, reserve):
    with _ticket_lock(directory):
        total = count = 0
        for path in directory.iterdir():
            try:
                metadata = path.lstat()
            except FileNotFoundError:
                continue  # Another confirmed ticket was removed.
            if not stat.S_ISREG(metadata.st_mode):
                raise UsageTransportError('Unexpected entry in private ticket store')
            if path.name.startswith('.prepared-'):
                # Submission starts only after the prepared ticket is renamed
                # and fsynced. Under this lock, these are abandoned pre-sends.
                path.unlink()
                continue
            # A recovered ticket is only a handle; its durable receipt remains
            # authoritative. Reclaim confirmed handles under admission's lock,
            # preserving recover(ticket)'s repeatable, read-only API until then.
            if path.suffix == '.json' and len(path.stem) == 32 and all(c in '0123456789abcdef' for c in path.stem):
                try:
                    ticket_record = _read(path)
                    sequence = _confirmed_sequence(ticket_record)
                    if sequence is None:
                        raise UsageUncertainError(path)
                    try:
                        original_sequence = _recover_receipt(path)
                    except UsageUncertainError:
                        # Native retention may expire after the SDK already
                        # durably confirmed. This is known, not a new guess.
                        if (Path(ticket_record['receipt_directory']) / ('report-' + ticket_record['report_id'] + '.json')).exists():
                            raise
                        original_sequence = sequence
                    if original_sequence != sequence:
                        raise UsageTransportError('Confirmed sequence changed')
                except (UsageTransportError, OSError, ValueError, KeyError, TypeError):
                    pass  # Uncertain/corrupt tickets are never guessed away.
                else:
                    try:
                        path.unlink()
                        _sync_dir(directory)
                        continue
                    except FileNotFoundError:
                        continue
                    except OSError:
                        pass  # Failed retirement still consumes physical capacity.
            total += metadata.st_size
            count += 1
        if total + reserve > _MAX_TICKET_BYTES or count >= _MAX_TICKET_FILES or shutil.disk_usage(directory).free < _MIN_FREE_BYTES + reserve:
            raise UsageTransportError('Ticket storage capacity exhausted; recover existing tickets in ' + str(directory))
        yield


def recover(ticket):
    """Confirm without resubmitting; make only confirmed handles reclaimable.

    Admission retires handles after rechecking their complete durable receipt.
    In-flight handles without this explicit confirmation are never collected.
    """
    ticket = Path(ticket)
    try:
        sequence = _recover_receipt(ticket)
    except UsageUncertainError:
        record = _read(ticket)
        sequence = _confirmed_sequence(record)
        if sequence is None or (Path(record['receipt_directory']) / ('report-' + record['report_id'] + '.json')).exists():
            raise
        return sequence
    with _ticket_lock(ticket.parent):
        try:
            record = _read(ticket)
        except FileNotFoundError:
            return sequence  # A concurrent confirmed-handle retirement won.
        if _confirmed_sequence(record) == sequence:
            return sequence
        record['confirmed_sequence'] = sequence
        record['confirmed_record_sha256'] = _confirmation_digest(record)
        prepared = ticket.parent / ('.prepared-' + uuid.uuid4().hex)
        try:
            fd = os.open(prepared, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
            with os.fdopen(fd, 'w') as target:
                json.dump(record, target, ensure_ascii=False, allow_nan=False, separators=(',', ':'))
                target.flush()
                os.fsync(target.fileno())
            os.replace(prepared, ticket)
            _sync_dir(ticket.parent)
        finally:
            prepared.unlink(missing_ok=True)
    return sequence


class Reporter:
    def __init__(self, path, token, timeout=30, receipt_directory=None, ticket_directory=None, max_report_bytes=4194304):
        if not path or not token or len(token) != 32 or not token.isascii():
            raise UsageTransportError('Local usage capability unavailable')
        self._path = str(path)
        self._token = token.encode('ascii')
        self._timeout = timeout
        self._receipts = receipt_directory
        self._tickets = ticket_directory
        self._limit = int(max_report_bytes)
        if not 0 < self._limit <= 4194304:
            raise UsageTransportError('Invalid physical report byte limit')
        self.last_ticket = None

    @classmethod
    def from_env(cls):
        return cls(os.environ.get('CODEX_USAGE_SOCKET'), os.environ.get('CODEX_USAGE_TOKEN'),
                   receipt_directory=os.environ.get('CODEX_USAGE_RECEIPTS'),
                   max_report_bytes=os.environ.get('CODEX_USAGE_MAX_REPORT_BYTES', 4194304))

    def _send(self, operation, receipt_id, payload=b''):
        try:
            with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as stream:
                stream.settimeout(self._timeout)
                stream.connect(self._path)
                stream.sendall(b'USG2' + self._token + operation + receipt_id.encode('ascii') + struct.pack('>Q', len(payload)) + payload)
                with stream.makefile('rb') as response:
                    ack = json.loads(response.readline(4096))
                if ack.get('ok') is not True or type(ack.get('sequence')) is not int or ack['sequence'] < 0:
                    raise ValueError('negative acknowledgment')
                return ack['sequence']
        except (OSError, ValueError, KeyError, TypeError):
            raise UsageTransportError('Usage was not durably acknowledged') from None

    def _ticket_directory(self):
        return Path(self._tickets or (Path(tempfile.gettempdir()) / ('codex-usage-tickets-' + str(os.getuid()))))

    def _query(self, ticket, receipt_id, record):
        sequence = self._send(b'Q', receipt_id)
        confirmed = _recover_record(record, ticket)
        if confirmed != sequence:
            raise UsageTransportError('Receipt sequence mismatch')
        return confirmed

    def ensure_ready(self):
        with _ticket_store(self._ticket_directory(), self._limit + 2048):
            pass
        return self._send(b'R', '0' * 32)

    def recover(self, ticket):
        """Recover one original submission; never execute the provider again.

        When the original call is still active, an explicit recovery may resend
        only the same receipt ID and payload. The broker returns its original
        sequence or durably accepts it once. Closed calls use offline receipts.
        """
        ticket = Path(ticket)
        record = _read(ticket)
        if str(self._receipts) != record.get('receipt_directory'):
            raise UsageTransportError('Receipt belongs to a different original call')
        try:
            return recover(ticket)
        except UsageUncertainError:
            pass
        except FileNotFoundError:
            return _recover_record(record, ticket)
        data = json.dumps(record['payload'], ensure_ascii=False, allow_nan=False, separators=(',', ':')).encode('utf-8')
        if len(data) > self._limit:
            raise UsageTransportError('Usage report exceeds physical transport byte limit')
        try:
            sequence = self._send(b'P', record['report_id'], data)
        except UsageTransportError:
            try:
                sequence = self._query(ticket, record['report_id'], record)
            except UsageTransportError:
                sequence = _recover_record(record, ticket)
        # All successful explicit-recovery paths make the handle reclaimable,
        # including a retry whose original P or ACK was missing.
        try:
            confirmed = recover(ticket)
        except FileNotFoundError:
            confirmed = _recover_record(record, ticket)
        if confirmed != sequence:
            raise UsageTransportError('Recovered receipt sequence mismatch')
        return confirmed

    def report(self, payload):
        data = json.dumps(payload, ensure_ascii=False, allow_nan=False, separators=(',', ':')).encode('utf-8')
        if len(data) > self._limit:
            raise UsageTransportError('Usage report exceeds physical transport byte limit')
        if not self._receipts:
            raise UsageTransportError('Durable receipt directory unavailable')
        directory = self._ticket_directory()
        receipt_id = uuid.uuid4().hex
        ticket = directory / (receipt_id + '.json')
        header = json.dumps({'version': 2, 'report_id': receipt_id, 'receipt_directory': str(self._receipts)}, ensure_ascii=False, separators=(',', ':')).encode('utf-8')
        prepared = header[:-1] + b',"payload":' + data + b'}'
        # Retain the immutable submission snapshot while its ACK is pending;
        # another explicit recovery may retire the on-disk handle meanwhile.
        record = json.loads(prepared)
        with _ticket_store(directory, len(prepared)):
            temporary = directory / ('.prepared-' + receipt_id)
            try:
                fd = os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
                with os.fdopen(fd, 'wb') as f:
                    f.write(prepared)
                    f.flush()
                    os.fsync(f.fileno())
                os.replace(temporary, ticket)
                _sync_dir(directory)
            finally:
                temporary.unlink(missing_ok=True)
        self.last_ticket = str(ticket)
        try:
            sequence = self._send(b'P', receipt_id, data)
        except UsageTransportError:
            try:
                sequence = self._query(ticket, receipt_id, record)
            except UsageTransportError:
                sequence = _recover_record(record, ticket)
        try:
            ticket.unlink()
            _sync_dir(directory)
        except OSError:
            pass  # A confirmed receipt stays confirmed even if ticket cleanup fails.
        return sequence


if __name__ == '__main__':
    import argparse
    parser = argparse.ArgumentParser(description='Recover an original usage receipt without resubmitting')
    parser.add_argument('--recover', type=Path, required=True)
    args = parser.parse_args()
    print(json.dumps({'confirmed_sequence': recover(args.recover)}))
