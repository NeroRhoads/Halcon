#!/usr/bin/env python3
"""Preparar Halcon: convierte el codigo de RethinkDNS (celzero/rethink-app) en Halcon.

Uso: python3 preparar.py <carpeta del codigo>
Si el codigo original cambio y algo no se encuentra, falla diciendo que.
"""
import pathlib
import re
import sqlite3
import sys

APP_ID = "gonzalo.halcon"
NOMBRE = "Halcón"

raiz = pathlib.Path(sys.argv[1] if len(sys.argv) > 1 else ".")
res = raiz / "app/src/main/res"
JAVA = "app/src/main/java/com/celzero/bravedns"


def falla(msg):
    print(f"::error::preparar.py (Halcon): {msg}")
    sys.exit(1)


def leer(rel):
    ruta = raiz / rel
    if not ruta.exists():
        falla(f"no existe {rel}")
    return ruta, ruta.read_text(encoding="utf-8")


def cambiar(rel, viejo_regex, nuevo, minimo=1, desc=""):
    ruta, t = leer(rel)
    t2, n = re.subn(viejo_regex, nuevo, t)
    if n < minimo:
        falla(f"no encontre {desc or viejo_regex} en {rel} ({n} de {minimo})")
    ruta.write_text(t2, encoding="utf-8")
    return n


def escribir(rel, texto):
    ruta = raiz / rel
    ruta.parent.mkdir(parents=True, exist_ok=True)
    ruta.write_text(texto, encoding="utf-8")


# 0. Repositorios de plugins (v0.5.8 solo buscaba en el portal de Gradle y no encontraba
#    KSP; el RethinkDNS mas nuevo ya trae este bloque, entonces solo se agrega si falta)
S = "settings.gradle.kts"
ruta, t = leer(S)
if "pluginManagement" not in t:
    ruta.write_text("""pluginManagement {
    repositories {
        google {
            content {
                includeGroupByRegex("com\\\\.android.*")
                includeGroupByRegex("com\\\\.google.*")
                includeGroupByRegex("androidx.*")
            }
        }
        mavenCentral()
        gradlePluginPortal()
    }
}

""" + t, encoding="utf-8")
    print("[0] repositorios de plugins agregados")
else:
    print("[0] repositorios de plugins: ya venian")

# 1. ID de la app y solo arm64 (un APK mas ligero, compila mas rapido)
G = "app/build.gradle.kts"
cambiar(G, r'applicationId = "com\.celzero\.bravedns"', f'applicationId = "{APP_ID}"',
        desc="applicationId")
cambiar(G, r'include\("x86", "armeabi-v7a", "arm64-v8a", "x86_64"\)', 'include("arm64-v8a")',
        desc="lista de ABIs")
cambiar(G, r"isUniversalApk = true", "isUniversalApk = false", desc="isUniversalApk")
# Los filtros de ABI del ndk (solo para los simbolos de Crashlytics) chocan con la lista de
# splits cuando solo queda arm64; se quitan y manda la lista de splits
cambiar(G, r'\n[ \t]*abiFilters\.addAll\(listOf\("arm64-v8a", "armeabi-v7a", "x86_64"\)\)', "",
        desc="abiFilters del ndk")
# Sin firma de Gradle (la clave de Rethink no existe aqui); el workflow firma despues
# con la clave colibri, igual que en Calandria
cambiar(G, r'(\n[ \t]*)signingConfigs\.getByName\("config"\)', r"\1null",
        desc="firma de release (config)")
# La app se reconoce a si misma por su paquete (para no bloquearse sola)
cambiar(f"{JAVA}/util/Constants.kt", r'RETHINK_PACKAGE = "com\.celzero\.bravedns"',
        f'RETHINK_PACKAGE = "{APP_ID}"', desc="RETHINK_PACKAGE")
print(f"[1] ID = {APP_ID}, solo arm64")

# 2. Valores iniciales: DNS cifrado con Quad9 y red de casa fuera del tunel
PS = f"{JAVA}/service/PersistentState.kt"
cambiar(PS, r"withDefault<Int>\(AppConfig\.DnsType\.RETHINK_REMOTE\.type\)",
        "withDefault<Int>(AppConfig.DnsType.DOH.type)", desc="dnsType por defecto")
cambiar(PS, r'withDefault<String>\(context\.getString\(R\.string\.default_dns_name\)\)',
        'withDefault<String>("Quad9 Secure")', desc="connectedDnsName por defecto")
cambiar(PS, r"Constants\.DEFAULT_DNS_LIST\[1\]\.url", "Constants.DEFAULT_DNS_LIST[4].url",
        minimo=2, desc="DNS de respaldo (Rethink -> Quad9)")
cambiar(PS, r'booleanPref\("private_ips"\)\.withDefault<Boolean>\(Utilities\.isPlayStoreFlavour\(\)\)',
        'booleanPref("private_ips").withDefault<Boolean>(true)', desc="private_ips por defecto")
cambiar(PS, r"privateIps = Utilities\.isPlayStoreFlavour\(\)", "privateIps = true",
        desc="privateIps al restablecer")
_, t = leer(f"{JAVA}/util/Constants.kt")
if 'DefaultDnsServer(4, "Quad9", "https://dns.quad9.net/dns-query"' not in t:
    falla("DEFAULT_DNS_LIST[4] ya no es Quad9")
# En cada actualizacion Rethink copia "allow_bypass" encima de "No enrutar IPs privadas";
# en Halcon se respeta lo que elija el usuario.
HS = f"{JAVA}/ui/HomeScreenActivity.kt"
cambiar(HS, r"persistentState\.privateIps = allowBypass", "Unit", desc="migracion de privateIps")
cambiar(HS, r"persistentState\.privateIps = isPlayStoreFlavour\(\)", "Unit",
        desc="migracion de privateIps (error)")
# Quad9 Secure seleccionado en la base de datos que trae la app
dbs = list((raiz / "app/src/main/assets/database").glob("rethink_v*.db"))
if len(dbs) != 1:
    falla(f"esperaba 1 base de datos en assets/database, hay {len(dbs)}")
con = sqlite3.connect(dbs[0])
con.execute("UPDATE DoHEndpoint SET isSelected = 0")
n = con.execute("UPDATE DoHEndpoint SET isSelected = 1 WHERE dohURL = "
                "'https://dns.quad9.net/dns-query'").rowcount
con.commit()
con.execute("VACUUM")
con.close()
if n != 1:
    falla(f"no encontre Quad9 en DoHEndpoint de {dbs[0].name}")
print("[2] DNS inicial Quad9 (DoH), red de casa fuera del tunel")

# 3. Textos: "Rethink" -> "Halcón" en todos los idiomas, menos los que hablan del
#    proyecto o los servicios reales de Rethink (su DNS, RPN/Plus, patrocinio, acerca de...)
DEJAR = ("rpn", "plus", "sponsor", "sponser", "about", "mail", "dc_rethink", "device_",
         "tour_", "server_selection", "website", "privacy", "donat", "github", "whats_new",
         "slide_1", "contributors", "dns_explanation")
bloque = re.compile(r'(<string name="([^"]+)"[^>]*>)(.*?)(</string>)', re.S)


def cambiar_textos(m):
    nombre = m.group(2)
    if nombre == "app_name":
        return m.group(1) + NOMBRE + m.group(4)
    if any(k in nombre for k in DEJAR):
        return m.group(0)
    txt = (m.group(3).replace("RethinkDNS", NOMBRE).replace("Rethink DNS", NOMBRE)
           .replace("Rethink", NOMBRE))
    return m.group(1) + txt + m.group(4)


total = 0
base = 0
for f in sorted(res.glob("values*/strings.xml")):
    t = f.read_text(encoding="utf-8")
    t2 = bloque.sub(cambiar_textos, t)
    if t2 != t:
        n = t.count("Rethink") - t2.count("Rethink")
        total += n
        if f.parent.name == "values":
            base = n
        f.write_text(t2, encoding="utf-8")
if base < 40:
    falla(f"solo cambie {base} textos en values/strings.xml (esperaba 40 o mas)")
print(f"[3] {total} textos cambiados a {NOMBRE} ({base} en ingles)")

# 4. Icono: halcon peregrino de frente dentro de un escudo, sobre azul noche
CABEZA = """        <path android:fillColor="#2E8B7A" android:pathData="M70 12 L118 30 V68 Q118 108 70 130 Q22 108 22 68 V30 Z"/>
        <path android:fillColor="#3E4A57" android:pathData="M70 28 Q106 28 106 64 Q106 94 70 112 Q34 94 34 64 Q34 28 70 28Z"/>
        <path android:fillColor="#EDE6D6" android:pathData="M43 78a12 17 0 1 0 24 0a12 17 0 1 0 -24 0Z"/>
        <path android:fillColor="#EDE6D6" android:pathData="M73 78a12 17 0 1 0 24 0a12 17 0 1 0 -24 0Z"/>
        <path android:fillColor="#1E2630" android:pathData="M51 58 Q44 78 51 94 Q58 78 56 58Z"/>
        <path android:fillColor="#1E2630" android:pathData="M89 58 Q96 78 89 94 Q82 78 84 58Z"/>
        <path android:strokeColor="#1E2630" android:strokeWidth="4" android:strokeLineCap="round" android:pathData="M46 48 L64 52"/>
        <path android:strokeColor="#1E2630" android:strokeWidth="4" android:strokeLineCap="round" android:pathData="M94 48 L76 52"/>
        <path android:fillColor="#F2C230" android:pathData="M50 58a8 8 0 1 0 16 0a8 8 0 1 0 -16 0Z"/>
        <path android:fillColor="#F2C230" android:pathData="M74 58a8 8 0 1 0 16 0a8 8 0 1 0 -16 0Z"/>
        <path android:fillColor="#111111" android:pathData="M53 58a5 5 0 1 0 10 0a5 5 0 1 0 -10 0Z"/>
        <path android:fillColor="#111111" android:pathData="M77 58a5 5 0 1 0 10 0a5 5 0 1 0 -10 0Z"/>
        <path android:fillColor="#FFFFFF" android:pathData="M58.4 56a1.6 1.6 0 1 0 3.2 0a1.6 1.6 0 1 0 -3.2 0Z"/>
        <path android:fillColor="#FFFFFF" android:pathData="M82.4 56a1.6 1.6 0 1 0 3.2 0a1.6 1.6 0 1 0 -3.2 0Z"/>
        <path android:fillColor="#F2C230" android:pathData="M63 66 H77 L75 72 H65Z"/>
        <path android:fillColor="#2B2F36" android:pathData="M65 72 H75 Q74 85 70 92 Q66 85 65 72Z"/>
"""
SILUETA = """        <path android:fillColor="#FFFFFF" android:fillType="evenOdd" android:pathData="M70 12 L118 30 V68 Q118 108 70 130 Q22 108 22 68 V30 ZM70 28 Q106 28 106 64 Q106 94 70 112 Q34 94 34 64 Q34 28 70 28Z"/>
        <path android:fillColor="#FFFFFF" android:fillType="evenOdd" android:pathData="M70 34 Q100 34 100 64 Q100 90 70 106 Q40 90 40 64 Q40 34 70 34ZM50 58a8 8 0 1 0 16 0a8 8 0 1 0 -16 0ZM74 58a8 8 0 1 0 16 0a8 8 0 1 0 -16 0ZM51 68 Q45 81 51 94 Q57 81 56 68ZM89 68 Q95 81 89 94 Q83 81 84 68ZM64 66 H76 L75 72 Q74 85 70 92 Q66 85 65 72Z"/>
        <path android:fillColor="#FFFFFF" android:pathData="M55 58a3 3 0 1 0 6 0a3 3 0 1 0 -6 0Z"/>
        <path android:fillColor="#FFFFFF" android:pathData="M79 58a3 3 0 1 0 6 0a3 3 0 1 0 -6 0Z"/>
"""


def vector(cuerpo, tam, escala, fondo=""):
    return f"""<vector xmlns:android="http://schemas.android.com/apk/res/android" android:width="{tam}dp" android:height="{tam}dp" android:viewportWidth="140" android:viewportHeight="140">
{fondo}    <group android:pivotX="70" android:pivotY="71" android:scaleX="{escala}" android:scaleY="{escala}">
{cuerpo}    </group>
</vector>
"""


escribir("app/src/main/res/drawable/halcon_frente.xml", vector(CABEZA, 108, "0.56"))
escribir("app/src/main/res/drawable/halcon_mono.xml", vector(SILUETA, 108, "0.56"))
escribir("app/src/main/res/drawable/halcon_fondo.xml",
         '<vector xmlns:android="http://schemas.android.com/apk/res/android" android:width="108dp" '
         'android:height="108dp" android:viewportWidth="140" android:viewportHeight="140">\n'
         '    <path android:fillColor="#13263F" android:pathData="M0 0h140v140H0z"/>\n</vector>\n')
ICONO = """<?xml version="1.0" encoding="utf-8"?>
<adaptive-icon xmlns:android="http://schemas.android.com/apk/res/android">
    <background android:drawable="@drawable/halcon_fondo" />
    <foreground android:drawable="@drawable/halcon_frente" />
    <monochrome android:drawable="@drawable/halcon_mono" />
</adaptive-icon>
"""
for nombre in ("ic_launcher.xml", "ic_launcher_round.xml"):
    leer(f"app/src/main/res/mipmap-anydpi-v26/{nombre}")
    escribir(f"app/src/main/res/mipmap-anydpi-v26/{nombre}", ICONO)
# Logo dentro de la app (bienvenida y bloqueo de la app)
pngs = list(res.glob("drawable*/ic_launcher.png"))
if not pngs:
    falla("no encontre los PNG de drawable/ic_launcher")
for p in pngs:
    p.unlink()
escribir("app/src/main/res/drawable/ic_launcher.xml", vector(
    CABEZA, 108, "0.86",
    '    <path android:fillColor="#13263F" android:pathData="M28 0h84a28 28 0 0 1 28 28v84a28 28 0 0 1 -28 28h-84a28 28 0 0 1 -28 -28v-84a28 28 0 0 1 28 -28z"/>\n'))
print(f"[4] icono de Halcon listo ({len(pngs)} PNG del logo reemplazados)")

# 5. Icono de notificaciones: silueta del halcon con su escudo
pngs = list(res.glob("drawable*/ic_notification_icon.png"))
if not pngs:
    falla("no encontre los PNG de ic_notification_icon")
for p in pngs:
    p.unlink()
escribir("app/src/main/res/drawable/ic_notification_icon.xml", vector(SILUETA, 24, "1"))
print(f"[5] icono de notificaciones ({len(pngs)} PNG reemplazados)")

# 6. Tema Halcon (solo colores): azul noche, verde del escudo, ojo amarillo
COLORES = {
    # oscuro (el tema principal de Halcon)
    "colorPrimary": "#1D3150", "colorPrimaryDark": "#2A4166", "colorSecondary": "#2A4166",
    "colorBackgroundFloating": "#0F1E33", "navBarColor": "#0F1E33", "colorSurface": "#0F1E33",
    "colorSurfaceContainerDark": "#172A45", "colorSurfaceVariantDark": "#1F3554",
    "border": "#2A4166", "accentGood": "#4FC3A8", "tabIndicator": "#F2C230",
    "colorControlActivated": "#FF4FC3A8", "chipTextPositive": "#4FC3A8",
    "chipColorBgHighlight": "#902E8B7A", "buttonBackground": "#2E8B7A",
    "chipBackgroundColor": "#2E8B7A", "btmSheetBgColor": "#172A45",
    "btmSheetCardBgColor": "#1F3554", "primaryLightColorText": "#B5C3D6",
    "vpnHeaderGradientStart": "#331D3150", "vpnHeaderGradientCenter": "#334FC3A8",
    "vpnHeaderGradientEnd": "#33F2C230",
    # claro
    "colorPrimaryDarkLight": "#13263F", "accentGoodLight": "#1F6F5F",
    "colorControlActivatedLight": "#1F6F5F", "buttonBackgroundLight": "#F01F6F5F",
    "tabIndicatorLight": "#C9971A", "homeScreenBtnBackgroundLight": "#E3EEF0",
    "chipColorBgHighlightLight": "#901F6F5F", "colorSurfaceLight": "#F7F9FB",
    "colorSurfaceContainerLight": "#EEF2F6", "colorSurfaceVariantLight": "#E3E9F0",
    "vpnHeaderGradientStartLight": "#9913263F", "vpnHeaderGradientCenterLight": "#991F3554",
    "vpnHeaderGradientEndLight": "#992E8B7A",
    # negro puro
    "colorSecondaryBlack": "#4FC3A8", "accentGoodBlack": "#4FC3A8",
    "chipBackgroundColorBlack": "#2E8B7A", "buttonBackgroundBlack": "#4FC3A8",
    "tabIndicatorBlack": "#F2C230", "colorControlActivatedBlack": "#4FC3A8",
    "chipColorBgHighlightBlack": "#902E8B7A", "vpnHeaderGradientEndBlack": "#33F2C230",
    # fondo del icono heredado
    "ic_launcher_background": "#13263F",
}
for nombre, color in COLORES.items():
    rel = ("app/src/main/res/values/ic_launcher_background.xml" if nombre == "ic_launcher_background"
           else "app/src/main/res/values/colors.xml")
    cambiar(rel, rf'(<color name="{nombre}">)[^<]*(</color>)',
            lambda m, c=color: m.group(1) + c + m.group(2), desc=f"color {nombre}")
print(f"[6] tema Halcon ({len(COLORES)} colores)")

print("Listo: codigo preparado para Halcon")
