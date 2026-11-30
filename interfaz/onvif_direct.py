import base64
import hashlib
import os
import uuid
import xml.etree.ElementTree as ET
from datetime import datetime, timezone

import requests
from xml.sax.saxutils import escape

SOAP_NS = "http://www.w3.org/2003/05/soap-envelope"
WSSE_NS = "http://docs.oasis-open.org/wss/2004/01/oasis-200401-wss-wssecurity-secext-1.0.xsd"
WSU_NS = "http://docs.oasis-open.org/wss/2004/01/oasis-200401-wss-wssecurity-utility-1.0.xsd"
TDS_NS = "http://www.onvif.org/ver10/device/wsdl"
TT_NS = "http://www.onvif.org/ver10/schema"

PASSWORD_DIGEST_TYPE = (
    "http://docs.oasis-open.org/wss/2004/01/"
    "oasis-200401-wss-username-token-profile-1.0#PasswordDigest"
)
BASE64_BINARY_TYPE = (
    "http://docs.oasis-open.org/wss/2004/01/"
    "oasis-200401-wss-wssecurity-secext-1.0.xsd#Base64Binary"
)


def _et(tag):
    return f"{{{tag}}}"


def _soap_fault(resp):
    try:
        root = ET.fromstring(resp.content)
        fault = root.find(f".//{_et(SOAP_NS)}Fault")
        if fault is None:
            return None
        texto = " ".join(
            elemento.text.strip()
            for elemento in fault.iter()
            if elemento.text and elemento.text.strip()
        )
        return texto or "Camera SOAP fault"
    except Exception:
        return None


def _security_header(usuario, contrasena):
    nonce = os.urandom(16)
    creado = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    digest = base64.b64encode(
        hashlib.sha1(nonce + creado.encode("utf-8") + contrasena.encode("utf-8")).digest()
    ).decode("ascii")
    nonce_b64 = base64.b64encode(nonce).decode("ascii")

    return f"""
    <wsse:Security xmlns:wsse="{WSSE_NS}" xmlns:wsu="{WSU_NS}"
                   s:mustUnderstand="1">
      <wsse:UsernameToken wsu:Id="{uuid.uuid4()}">
        <wsse:Username>{usuario}</wsse:Username>
        <wsse:Password Type="{PASSWORD_DIGEST_TYPE}">{digest}</wsse:Password>
        <wsse:Nonce EncodingType="{BASE64_BINARY_TYPE}">{nonce_b64}</wsse:Nonce>
        <wsu:Created>{creado}</wsu:Created>
      </wsse:UsernameToken>
    </wsse:Security>
    """


def obtener_url_media(ip, puerto, timeout=10):
    url = f"http://{ip}:{puerto}/onvif/device_service"

    sobre = f"""
    <s:Envelope xmlns:s="{SOAP_NS}"
                xmlns:tds="{TDS_NS}">
      <s:Body>
        <tds:GetCapabilities>
          <tds:Category>Media</tds:Category>
        </tds:GetCapabilities>
      </s:Body>
    </s:Envelope>
    """

    respuesta = requests.post(
        url,
        data=sobre.encode("utf-8"),
        headers={
            "Content-Type": (
                'application/soap+xml; charset=utf-8; '
                'action="http://www.onvif.org/ver10/device/wsdl/GetCapabilities"'
            )
        },
        timeout=timeout,
    )

    if respuesta.status_code != 200:
        raise RuntimeError(
            f"Could not get the Media service: HTTP {respuesta.status_code}"
        )

    raiz = ET.fromstring(respuesta.content)
    nodo_media = raiz.find(f".//{{{TT_NS}}}Media")
    url_media = (
        nodo_media.findtext(f"{{{TT_NS}}}XAddr")
        if nodo_media is not None
        else None
    )

    if not url_media:
        raise RuntimeError(
            "The camera did not report a URL for the ONVIF Media service."
        )

    return url_media


def consultar_perfiles_onvif(ip, puerto, usuario, contrasena, timeout=10):
    url_media = obtener_url_media(ip, puerto, timeout=timeout)

    sobre = f"""
    <s:Envelope xmlns:s="{SOAP_NS}"
                xmlns:trt="http://www.onvif.org/ver10/media/wsdl"
                xmlns:tt="{TT_NS}">
      <s:Header>{_security_header(usuario, contrasena)}</s:Header>
      <s:Body>
        <trt:GetProfiles/>
      </s:Body>
    </s:Envelope>
    """

    try:
        respuesta = requests.post(
            url_media,
            data=sobre.encode("utf-8"),
            headers={
                "Content-Type": (
                    'application/soap+xml; charset=utf-8; '
                    'action="http://www.onvif.org/ver10/media/wsdl/GetProfiles"'
                )
            },
            timeout=timeout,
        )
    except requests.exceptions.RequestException as error:
        raise RuntimeError(f"Could not connect to the Media service: {error}") from error

    if respuesta.status_code == 401:
        raise RuntimeError(
            "The camera rejected the ONVIF credentials (HTTP 401)."
        )

    if respuesta.status_code != 200:
        fallo = _soap_fault(respuesta) or respuesta.text[:300]
        raise RuntimeError(
            f"The Media service responded HTTP {respuesta.status_code}: {fallo}"
        )

    fallo = _soap_fault(respuesta)
    if fallo:
        raise RuntimeError(f"The Media service returned a SOAP fault: {fallo}")

    try:
        raiz = ET.fromstring(respuesta.content)
        perfiles = []
        for nodo in raiz.findall(
            ".//{http://www.onvif.org/ver10/media/wsdl}Profiles"
        ):
            perfiles.append(
                {
                    "token": nodo.get("token", ""),
                    "nombre": nodo.get(
                        "name",
                        nodo.findtext(f"{{{TT_NS}}}Name") or "",
                    ),
                }
            )
    except ET.ParseError as error:
        raise RuntimeError(f"The ONVIF response is not valid XML: {error}") from error

    if not perfiles:
        raise RuntimeError(
            "The Media service responded correctly but returned no profiles."
        )

    return perfiles
    
def obtener_url_stream_onvif(ip, puerto, usuario, contrasena, token_perfil, timeout=10):
    url_media = obtener_url_media(ip, puerto, timeout=timeout)

    sobre = f"""
    <s:Envelope xmlns:s="{SOAP_NS}"
                xmlns:trt="http://www.onvif.org/ver10/media/wsdl"
                xmlns:tt="{TT_NS}">
      <s:Header>{_security_header(usuario, contrasena)}</s:Header>
      <s:Body>
        <trt:GetStreamUri>
          <trt:StreamSetup>
            <tt:Stream>RTP-Unicast</tt:Stream>
            <tt:Transport>
              <tt:Protocol>RTSP</tt:Protocol>
            </tt:Transport>
          </trt:StreamSetup>
          <trt:ProfileToken>{token_perfil}</trt:ProfileToken>
        </trt:GetStreamUri>
      </s:Body>
    </s:Envelope>
    """

    respuesta = requests.post(
        url_media,
        data=sobre.encode("utf-8"),
        headers={
            "Content-Type": (
                'application/soap+xml; charset=utf-8; '
                'action="http://www.onvif.org/ver10/media/wsdl/GetStreamUri"'
            )
        },
        timeout=timeout,
    )

    if respuesta.status_code == 401:
        raise RuntimeError("The camera rejected the ONVIF credentials (HTTP 401).")

    if respuesta.status_code != 200:
        fallo = _soap_fault(respuesta) or respuesta.text[:300]
        raise RuntimeError(
            f"The Media service responded HTTP {respuesta.status_code}: {fallo}"
        )

    fallo = _soap_fault(respuesta)
    if fallo:
        raise RuntimeError(f"The Media service returned a SOAP fault: {fallo}")

    raiz = ET.fromstring(respuesta.content)
    uri = raiz.findtext(".//{http://www.onvif.org/ver10/schema}Uri")

    if not uri:
        raise RuntimeError("The camera did not return an RTSP URL for the profile.")

    return uri


PTZ_NS = "http://www.onvif.org/ver20/ptz/wsdl"
TRT_NS = "http://www.onvif.org/ver10/media/wsdl"


def _soap_post(url, accion, cuerpo, usuario, contrasena, timeout=6):
    sobre = f"""
    <s:Envelope xmlns:s="{SOAP_NS}">
      <s:Header>{_security_header(usuario, contrasena)}</s:Header>
      <s:Body>{cuerpo}</s:Body>
    </s:Envelope>
    """
    try:
        r = requests.post(
            url,
            data=sobre.encode("utf-8"),
            headers={"Content-Type": f'application/soap+xml; charset=utf-8; action="{accion}"'},
            timeout=timeout,
        )
    except requests.exceptions.RequestException as error:
        raise RuntimeError(f"No connection to the camera: {error}") from error
    if r.status_code == 401:
        raise RuntimeError("The camera rejected the ONVIF credentials (HTTP 401).")
    fallo = _soap_fault(r)
    if r.status_code != 200 or fallo:
        raise RuntimeError(fallo or f"HTTP {r.status_code}")
    return ET.fromstring(r.content)


def preparar_ptz(ip, puerto, usuario, contrasena, timeout=8):
    dispositivo = f"http://{ip}:{puerto}/onvif/device_service"
    raiz = _soap_post(
        dispositivo, f"{TDS_NS}/GetCapabilities",
        f'<tds:GetCapabilities xmlns:tds="{TDS_NS}"><tds:Category>All</tds:Category></tds:GetCapabilities>',
        usuario, contrasena, timeout,
    )
    url_media = raiz.findtext(f".//{{{TT_NS}}}Media/{{{TT_NS}}}XAddr")
    url_ptz = raiz.findtext(f".//{{{TT_NS}}}PTZ/{{{TT_NS}}}XAddr")
    if not url_ptz:
        raise RuntimeError("The camera does not advertise a PTZ service over ONVIF.")
    if not url_media:
        raise RuntimeError("The camera does not advertise a Media service over ONVIF.")

    raiz = _soap_post(
        url_media, f"{TRT_NS}/GetProfiles",
        f'<trt:GetProfiles xmlns:trt="{TRT_NS}"/>',
        usuario, contrasena, timeout,
    )
    for nodo in raiz.iter(f"{{{TRT_NS}}}Profiles"):
        if nodo.find(f"{{{TT_NS}}}PTZConfiguration") is not None:
            return url_ptz, nodo.get("token", "")
    raise RuntimeError("None of the camera's profiles has a PTZ configuration.")


def ptz_mover(url_ptz, usuario, contrasena, token, x, y, timeout=5):
    _soap_post(
        url_ptz, f"{PTZ_NS}/ContinuousMove",
        f'<tptz:ContinuousMove xmlns:tptz="{PTZ_NS}" xmlns:tt="{TT_NS}">'
        f"<tptz:ProfileToken>{escape(token)}</tptz:ProfileToken>"
        f'<tptz:Velocity><tt:PanTilt x="{x}" y="{y}"/></tptz:Velocity>'
        f"</tptz:ContinuousMove>",
        usuario, contrasena, timeout,
    )


def ptz_parar(url_ptz, usuario, contrasena, token, timeout=5):
    _soap_post(
        url_ptz, f"{PTZ_NS}/Stop",
        f'<tptz:Stop xmlns:tptz="{PTZ_NS}">'
        f"<tptz:ProfileToken>{escape(token)}</tptz:ProfileToken>"
        f"<tptz:PanTilt>true</tptz:PanTilt><tptz:Zoom>true</tptz:Zoom></tptz:Stop>",
        usuario, contrasena, timeout,
    )
