import socket
import subprocess
import time
import uuid
import xml.etree.ElementTree as ET
from urllib.parse import urlsplit, urlunsplit, quote, unquote


def split_url(url):
    p = urlsplit(url.strip())
    if p.scheme.lower() != 'rtsp' or not p.hostname:
        raise ValueError('Enter an rtsp:// URL with a valid address.')
    if p.port is not None and (not 1 <= p.port <= 65535):
        raise ValueError('RTSP port out of range.')
    return p


def with_credentials(url, username, password):
    p = split_url(url)
    if password and (not username):
        raise ValueError('Enter the username as well as the password.')
    host = '[' + p.hostname + ']' if ':' in p.hostname else p.hostname
    if p.port is not None:
        host += ':' + str(p.port)
    auth = quote(username, safe='') + ':' + quote(password, safe='') + '@' if username else ''
    return urlunsplit(('rtsp', auth + host, p.path, p.query, p.fragment))


def without_credentials(url):
    return with_credentials(url, '', '')


def make_url(kind, host, port, username, password, channel='1', stream='Secondary', path=''):
    host = host.strip().strip('[]')
    if not host or any(c.isspace() for c in host) or any(c in host for c in '/@?#'):
        raise ValueError('Enter only the camera IP or name, without http:// or a path.')
    port = int(port)
    if not 1 <= port <= 65535:
        raise ValueError('RTSP port out of range.')
    channel = int(channel)
    if channel < 1:
        raise ValueError('Channel must be 1 or greater.')
    if kind == 'Imou / Dahua':
        path = '/cam/realmonitor?channel=%d&subtype=%d' % (channel, 0 if stream == 'Main' else 1)
    elif kind == 'Axis':
        path = '/axis-media/media.amp'
    elif kind == 'Reolink':
        path = '/Preview_%02d_%s' % (channel, 'main' if stream == 'Main' else 'sub')
    else:
        if not path.strip():
            raise ValueError('Enter the RTSP path for the model or use an ONVIF profile.')
        path = '/' + path.strip().lstrip('/')
    authority = '[' + host + ']' if ':' in host else host
    return with_credentials('rtsp://' + authority + ':' + str(port) + path, username, password)


def parse_discovery(data):
    root = ET.fromstring(data)
    devices = []
    for match in root.iter():
        if match.tag.rsplit('}', 1)[-1] != 'ProbeMatch':
            continue
        addresses, name = ([], '')
        for item in match.iter():
            tag = item.tag.rsplit('}', 1)[-1]
            if tag == 'XAddrs':
                addresses.extend((item.text or '').split())
            if tag == 'Scopes':
                for scope in (item.text or '').split():
                    if '/name/' in scope:
                        name = unquote(scope.split('/name/', 1)[1])
        for address in addresses:
            try:
                p = urlsplit(address)
                if p.scheme not in ('http', 'https') or not p.hostname:
                    continue
                devices.append({'name': name or p.hostname, 'host': p.hostname, 'port': p.port or (443 if p.scheme == 'https' else 80), 'service': address})
                break
            except ValueError:
                continue
    return devices


def _local_ipv4():
    addresses = set()
    try:
        for item in socket.getaddrinfo(socket.gethostname(), None, socket.AF_INET):
            addresses.add(item[4][0])
    except OSError:
        pass
    found = sorted(a for a in addresses if not a.startswith('127.'))
    return found or ['0.0.0.0']


def _probe_message(typed):
    probe_type = '<d:Types>dn:NetworkVideoTransmitter</d:Types>' if typed else ''
    return (
        '<s:Envelope xmlns:s="http://www.w3.org/2003/05/soap-envelope" '
        'xmlns:a="http://schemas.xmlsoap.org/ws/2004/08/addressing" '
        'xmlns:d="http://schemas.xmlsoap.org/ws/2005/04/discovery" '
        'xmlns:dn="http://www.onvif.org/ver10/network/wsdl"><s:Header>'
        '<a:MessageID>urn:uuid:' + str(uuid.uuid4()) + '</a:MessageID>'
        '<a:To>urn:schemas-xmlsoap-org:ws:2005:04:discovery</a:To>'
        '<a:Action>http://schemas.xmlsoap.org/ws/2005/04/discovery/Probe</a:Action>'
        '</s:Header><s:Body><d:Probe>' + probe_type + '</d:Probe></s:Body></s:Envelope>'
    ).encode()


def discover(seconds=6, rounds=3):
    results = {}
    socks = []
    try:
        for local in _local_ipv4():
            try:
                sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM, socket.IPPROTO_UDP)
                sock.setsockopt(socket.IPPROTO_IP, socket.IP_MULTICAST_TTL, 2)
                sock.bind((local, 0))
                if local != '0.0.0.0':
                    sock.setsockopt(socket.IPPROTO_IP, socket.IP_MULTICAST_IF, socket.inet_aton(local))
                sock.settimeout(0.1)
                socks.append(sock)
            except OSError:
                continue

        def send_probes():
            for typed in (True, False):
                message = _probe_message(typed)
                for sock in socks:
                    try:
                        sock.sendto(message, ('239.255.255.250', 3702))
                    except OSError:
                        pass

        start = time.monotonic()
        deadline = start + seconds
        interval = seconds / (rounds + 1)
        next_send = start
        sent = 0
        while time.monotonic() < deadline:
            if sent < rounds and time.monotonic() >= next_send:
                send_probes()
                sent += 1
                next_send += interval
            for sock in socks:
                try:
                    data, _ = sock.recvfrom(65535)
                except (socket.timeout, OSError):
                    continue
                if b'<!DOCTYPE' in data.upper() or b'<!ENTITY' in data.upper():
                    continue
                try:
                    for device in parse_discovery(data):
                        results[device['service']] = device
                except (ET.ParseError, ValueError):
                    continue
    finally:
        for sock in socks:
            sock.close()
    return list(results.values())


def test_video(payload):
    executable = payload.get('ffmpeg')
    if not executable:
        raise ValueError('ffmpeg.exe is missing next to the interface or in PATH.')
    split_url(payload['url'])
    command = [executable, '-hide_banner', '-nostdin', '-loglevel', 'error', '-rtsp_transport', payload.get('transport', 'tcp'), '-i', payload['url'], '-map', '0:v:0', '-frames:v', '1', '-an', '-progress', 'pipe:1', '-nostats', '-f', 'null', '-']
    try:
        result = subprocess.run(command, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=12, creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
    except subprocess.TimeoutExpired:
        raise ValueError('Timed out: check the IP, RTSP enabled, username, and password.')
    frames = [line.split('=', 1)[1].strip() for line in result.stdout.decode(errors='replace').splitlines() if line.startswith('frame=')]
    if result.returncode or not any(value.isdigit() and int(value) > 0 for value in frames):
        raise ValueError('No video was decoded. Check the URL, credentials, RTSP permissions, and codec.')
    return 'Connection successful: at least one frame was decoded.'
