import sys, os, time, base64, hashlib, datetime, argparse
import requests
import xml.etree.ElementTree as ET
from xml.sax.saxutils import escape

SOAP = "http://www.w3.org/2003/05/soap-envelope"
TDS = "http://www.onvif.org/ver10/device/wsdl"
TRT = "http://www.onvif.org/ver10/media/wsdl"
TPTZ = "http://www.onvif.org/ver20/ptz/wsdl"
TT = "http://www.onvif.org/ver10/schema"
WSSE = "http://docs.oasis-open.org/wss/2004/01/oasis-200401-wss-wssecurity-secext-1.0.xsd"
WSU = "http://docs.oasis-open.org/wss/2004/01/oasis-200401-wss-wssecurity-utility-1.0.xsd"
PWD_DIGEST = "http://docs.oasis-open.org/wss/2004/01/oasis-200401-wss-username-token-profile-1.0#PasswordDigest"
B64 = "http://docs.oasis-open.org/wss/2004/01/oasis-200401-wss-soap-message-security-1.0#Base64Binary"


def seguridad(usuario, clave):
    nonce = os.urandom(16)
    creado = datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    digest = base64.b64encode(hashlib.sha1(nonce + creado.encode() + clave.encode()).digest()).decode()
    return (f'<wsse:Security xmlns:wsse="{WSSE}" xmlns:wsu="{WSU}"><wsse:UsernameToken>'
            f'<wsse:Username>{escape(usuario)}</wsse:Username>'
            f'<wsse:Password Type="{PWD_DIGEST}">{digest}</wsse:Password>'
            f'<wsse:Nonce EncodingType="{B64}">{base64.b64encode(nonce).decode()}</wsse:Nonce>'
            f'<wsu:Created>{creado}</wsu:Created></wsse:UsernameToken></wsse:Security>')


def soap(url, accion, cuerpo, usuario, clave, timeout=8):
    sobre = (f'<s:Envelope xmlns:s="{SOAP}"><s:Header>{seguridad(usuario, clave)}</s:Header>'
             f'<s:Body>{cuerpo}</s:Body></s:Envelope>')
    r = requests.post(url, data=sobre.encode("utf-8"), timeout=timeout, headers={
        "Content-Type": f'application/soap+xml; charset=utf-8; action="{accion}"'})
    try:
        raiz = ET.fromstring(r.content)
    except ET.ParseError:
        raise RuntimeError(f"Respuesta no valida (HTTP {r.status_code}): {r.text[:200]}")
    fallo = raiz.find(f".//{{{SOAP}}}Fault")
    if fallo is not None or r.status_code != 200:
        motivo = " ".join(t.strip() for t in fallo.itertext() if t.strip()) if fallo is not None else ""
        raise RuntimeError(f"HTTP {r.status_code} {motivo}")
    return raiz


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("ip")
    ap.add_argument("puerto", type=int)
    ap.add_argument("usuario")
    ap.add_argument("clave")
    ap.add_argument("direccion", choices=["izquierda", "derecha", "arriba", "abajo"])
    ap.add_argument("--vel", type=float, default=0.4)
    ap.add_argument("--seg", type=float, default=0.6)
    a = ap.parse_args()

    dev = f"http://{a.ip}:{a.puerto}/onvif/device_service"
    r = soap(dev, f"{TDS}/GetCapabilities",
             f'<tds:GetCapabilities xmlns:tds="{TDS}"><tds:Category>All</tds:Category></tds:GetCapabilities>',
             a.usuario, a.clave)
    url_media = r.findtext(f".//{{{TT}}}Media/{{{TT}}}XAddr")
    url_ptz = r.findtext(f".//{{{TT}}}PTZ/{{{TT}}}XAddr")
    print("Media:", url_media)
    print("PTZ  :", url_ptz)
    if not url_ptz:
        sys.exit("La camara no anuncia servicio PTZ por ONVIF.")

    r = soap(url_media, f"{TRT}/GetProfiles", f'<trt:GetProfiles xmlns:trt="{TRT}"/>', a.usuario, a.clave)
    token = None
    for p in r.iter(f"{{{TRT}}}Profiles"):
        t = p.get("token")
        tiene_ptz = p.find(f"{{{TT}}}PTZConfiguration") is not None
        print("Perfil:", t, "| PTZ:", tiene_ptz)
        if tiene_ptz and token is None:
            token = t
    if not token:
        sys.exit("Ningun perfil tiene configuracion PTZ.")
    print("Usando perfil:", token)

    x, y = {"izquierda": (-a.vel, 0), "derecha": (a.vel, 0),
            "arriba": (0, a.vel), "abajo": (0, -a.vel)}[a.direccion]
    try:
        soap(url_ptz, f"{TPTZ}/ContinuousMove",
             f'<tptz:ContinuousMove xmlns:tptz="{TPTZ}" xmlns:tt="{TT}">'
             f'<tptz:ProfileToken>{escape(token)}</tptz:ProfileToken>'
             f'<tptz:Velocity><tt:PanTilt x="{x}" y="{y}"/></tptz:Velocity></tptz:ContinuousMove>',
             a.usuario, a.clave)
        print(f"Moviendo {a.direccion}...")
        time.sleep(a.seg)
    finally:
        soap(url_ptz, f"{TPTZ}/Stop",
             f'<tptz:Stop xmlns:tptz="{TPTZ}"><tptz:ProfileToken>{escape(token)}</tptz:ProfileToken>'
             f'<tptz:PanTilt>true</tptz:PanTilt><tptz:Zoom>true</tptz:Zoom></tptz:Stop>',
             a.usuario, a.clave)
        print("Stop enviado.")


if __name__ == "__main__":
    main()