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

# 2. Valores iniciales: DNS cifrado con Quad9
PS = f"{JAVA}/service/PersistentState.kt"
cambiar(PS, r"withDefault<Int>\(AppConfig\.DnsType\.RETHINK_REMOTE\.type\)",
        "withDefault<Int>(AppConfig.DnsType.DOH.type)", desc="dnsType por defecto")
cambiar(PS, r'withDefault<String>\(context\.getString\(R\.string\.default_dns_name\)\)',
        'withDefault<String>("Quad9 Secure")', desc="connectedDnsName por defecto")
cambiar(PS, r"Constants\.DEFAULT_DNS_LIST\[1\]\.url", "Constants.DEFAULT_DNS_LIST[4].url",
        minimo=2, desc="DNS de respaldo (Rethink -> Quad9)")
# "No enrutar IPs privadas" se queda APAGADO (como en el original): con "Bloquear conexiones
# sin VPN" de Android, lo que sale fuera del tunel se bloquea, incluida la red de casa.
# Asi la red de casa pasa por Halcon y funciona con el bloqueo encendido.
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
print("[2] DNS inicial Quad9 (DoH)")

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

# 7. Puente de la red de casa: Halcon escucha puertos TCP en la IP del Wi-Fi y pasa cada
#    conexion a 127.0.0.1 del mismo puerto. Sirve para que otros equipos de la casa se
#    conecten a un servidor del telefono con "Bloquear conexiones sin VPN" encendido:
#    Halcon no pasa por su propio tunel y Android siempre lo deja salir.
PUENTE = r'''package com.celzero.bravedns.service

import android.content.Context
import android.net.ConnectivityManager
import android.net.NetworkCapabilities
import android.util.Log
import java.io.IOException
import java.net.Inet4Address
import java.net.InetAddress
import java.net.InetSocketAddress
import java.net.ServerSocket
import java.net.Socket
import java.util.concurrent.ConcurrentHashMap
import java.util.concurrent.Executors

/** Halcon: puente de la red de casa (solo Wi-Fi, solo equipos de la misma red). */
object HalconPuente {
    private const val TAG = "HalconPuente"
    private const val PREFS = "halcon_puente"
    private const val CLAVE = "puertos"

    @Volatile private var activo = false
    @Volatile private var hilo: Thread? = null
    @Volatile private var ipActual: Inet4Address? = null
    @Volatile private var prefijo = 24
    private val servidores = ConcurrentHashMap<Int, ServerSocket>()
    private val pool = Executors.newCachedThreadPool { r ->
        Thread(r, "halcon-puente").apply { isDaemon = true }
    }

    fun puertos(ctx: Context): List<Int> {
        val texto = ctx.getSharedPreferences(PREFS, Context.MODE_PRIVATE).getString(CLAVE, "") ?: ""
        return normalizar(texto)
    }

    fun textoPuertos(ctx: Context): String = puertos(ctx).joinToString(",")

    fun guardar(ctx: Context, texto: String) {
        val lista = normalizar(texto).joinToString(",")
        ctx.getSharedPreferences(PREFS, Context.MODE_PRIVATE).edit().putString(CLAVE, lista).apply()
        hilo?.interrupt()
    }

    private fun normalizar(texto: String): List<Int> =
        texto.split(',', ' ', ';', '\n')
            .mapNotNull { it.trim().toIntOrNull() }
            .filter { it in 1..65535 }
            .distinct()
            .take(20)

    @Synchronized
    fun iniciar(ctx: Context) {
        if (activo) return
        activo = true
        val app = ctx.applicationContext
        hilo = Thread(Runnable { bucle(app) }, "halcon-puente-control").apply {
            isDaemon = true
            start()
        }
    }

    @Synchronized
    fun detener() {
        activo = false
        hilo?.interrupt()
        hilo = null
        cerrarTodo()
    }

    private fun bucle(ctx: Context) {
        while (activo) {
            try {
                revisar(ctx)
            } catch (e: Exception) {
                Log.w(TAG, "revisar: ${e.message}")
            }
            try {
                Thread.sleep(10_000)
            } catch (_: InterruptedException) {
                // aviso de cambio de puertos o de detener
            }
        }
        cerrarTodo()
    }

    private fun revisar(ctx: Context) {
        val lista = puertos(ctx)
        val wifi = if (lista.isEmpty()) null else ipWifi(ctx)
        if (wifi == null) {
            cerrarTodo()
            ipActual = null
            return
        }
        if (wifi.first != ipActual || wifi.second != prefijo) {
            cerrarTodo()
            ipActual = wifi.first
            prefijo = wifi.second
        }
        for (p in servidores.keys.toList()) {
            if (p !in lista) cerrar(p)
        }
        for (p in lista) {
            if (!servidores.containsKey(p)) abrir(wifi.first, p)
        }
    }

    @Suppress("DEPRECATION")
    private fun ipWifi(ctx: Context): Pair<Inet4Address, Int>? {
        val cm = ctx.getSystemService(ConnectivityManager::class.java) ?: return null
        for (red in cm.allNetworks) {
            val caps = cm.getNetworkCapabilities(red) ?: continue
            if (!caps.hasTransport(NetworkCapabilities.TRANSPORT_WIFI)) continue
            if (caps.hasTransport(NetworkCapabilities.TRANSPORT_VPN)) continue
            val lp = cm.getLinkProperties(red) ?: continue
            for (la in lp.linkAddresses) {
                val a = la.address
                if (a is Inet4Address && a.isSiteLocalAddress) return a to la.prefixLength
            }
        }
        return null
    }

    private fun abrir(ip: Inet4Address, puerto: Int) {
        val ss = ServerSocket()
        try {
            ss.reuseAddress = true
            ss.bind(InetSocketAddress(ip, puerto), 50)
        } catch (e: IOException) {
            Log.w(TAG, "no pude escuchar en ${ip.hostAddress}:$puerto (${e.message})")
            cerrarSilencio(ss)
            return
        }
        servidores[puerto] = ss
        Log.i(TAG, "escuchando en ${ip.hostAddress}:$puerto")
        pool.execute {
            while (!ss.isClosed) {
                val cliente = try {
                    ss.accept()
                } catch (_: IOException) {
                    break
                }
                if (!enMiRed(cliente.inetAddress)) {
                    Log.w(TAG, "rechazado ${cliente.inetAddress?.hostAddress} (no es de la red de casa)")
                    cerrarSilencio(cliente)
                    continue
                }
                atender(cliente, puerto)
            }
        }
    }

    private fun enMiRed(otra: InetAddress?): Boolean {
        val mia = ipActual ?: return false
        if (otra !is Inet4Address) return false
        val a = mia.address
        val b = otra.address
        var bits = prefijo
        for (i in 0 until 4) {
            val m = when {
                bits >= 8 -> 0xFF
                bits <= 0 -> 0
                else -> (0xFF shl (8 - bits)) and 0xFF
            }
            if ((a[i].toInt() and m) != (b[i].toInt() and m)) return false
            bits -= 8
        }
        return true
    }

    private fun atender(cliente: Socket, puerto: Int) {
        pool.execute {
            val destino = Socket()
            try {
                destino.connect(InetSocketAddress(InetAddress.getByName("127.0.0.1"), puerto), 5000)
                cliente.tcpNoDelay = true
                destino.tcpNoDelay = true
                val ida = pool.submit(Runnable { copiar(cliente, destino) })
                copiar(destino, cliente)
                ida.get()
            } catch (e: Exception) {
                Log.w(TAG, "puerto $puerto: ${e.message}")
            } finally {
                cerrarSilencio(cliente)
                cerrarSilencio(destino)
            }
        }
    }

    private fun copiar(de: Socket, a: Socket) {
        val buf = ByteArray(65536)
        try {
            val entrada = de.getInputStream()
            val salida = a.getOutputStream()
            while (true) {
                val n = entrada.read(buf)
                if (n < 0) break
                salida.write(buf, 0, n)
                salida.flush()
            }
        } catch (_: IOException) {
        } finally {
            try {
                a.shutdownOutput()
            } catch (_: Exception) {
            }
        }
    }

    private fun cerrar(puerto: Int) {
        servidores.remove(puerto)?.let { cerrarSilencio(it) }
    }

    private fun cerrarTodo() {
        for (p in servidores.keys.toList()) cerrar(p)
    }

    private fun cerrarSilencio(c: java.io.Closeable?) {
        try {
            c?.close()
        } catch (_: Exception) {
        }
    }
}
'''
escribir(f"{JAVA}/service/HalconPuente.kt", PUENTE)

# El puente arranca y se detiene con la VPN de Halcon
cambiar(f"{JAVA}/service/BraveVPNService.kt", r"(override fun onCreate\(\) \{\n)",
        r"\1        HalconPuente.iniciar(this)\n", desc="onCreate del servicio VPN")
cambiar(f"{JAVA}/service/BraveVPNService.kt", r"(override fun onDestroy\(\) \{\n)",
        r"\1        HalconPuente.detener()\n", desc="onDestroy del servicio VPN")

# Opcion en Configurar -> Red, debajo de "No enrutar IPs privadas"
FILA = """
                <com.google.android.material.divider.MaterialDivider
                    android:layout_width="match_parent"
                    android:layout_height="wrap_content"
                    android:layout_marginStart="56dp"
                    android:layout_marginTop="5dp"
                    android:layout_marginEnd="16dp"
                    android:layout_marginBottom="5dp" />

                <RelativeLayout
                    android:id="@+id/halcon_puente_rl"
                    android:layout_width="match_parent"
                    android:layout_height="wrap_content"
                    android:background="?android:attr/selectableItemBackground"
                    android:paddingTop="15dp"
                    android:paddingBottom="15dp">

                    <androidx.appcompat.widget.AppCompatImageView
                        android:id="@+id/halcon_puente_icon"
                        android:layout_width="wrap_content"
                        android:layout_height="wrap_content"
                        android:layout_centerVertical="true"
                        android:layout_marginStart="5dp"
                        android:layout_marginTop="5dp"
                        android:layout_marginEnd="5dp"
                        android:layout_marginBottom="5dp"
                        android:alpha="0.5"
                        android:padding="10dp"
                        android:src="@drawable/ic_private_network" />

                    <LinearLayout
                        android:layout_width="wrap_content"
                        android:layout_height="wrap_content"
                        android:layout_centerVertical="true"
                        android:layout_toEndOf="@id/halcon_puente_icon"
                        android:paddingEnd="16dp"
                        android:orientation="vertical">

                        <androidx.appcompat.widget.AppCompatTextView
                            style="@style/TextAppearance.Material3.BodyLarge.Emphasized"
                            android:layout_width="wrap_content"
                            android:layout_height="wrap_content"
                            android:text="Puertos de la red de casa" />

                        <androidx.appcompat.widget.AppCompatTextView
                            android:id="@+id/halcon_puente_desc"
                            style="@style/TextAppearance.Material3.BodyMedium"
                            android:layout_width="wrap_content"
                            android:layout_height="wrap_content"
                            android:paddingTop="3dp"
                            android:textColor="?attr/colorOnSurfaceVariant" />
                    </LinearLayout>

                </RelativeLayout>
"""
LAYOUT = "app/src/full/res/layout/activity_tunnel_settings.xml"
cambiar(LAYOUT,
        r'(?s)(android:id="@\+id/settings_activity_lan_traffic_switch".*?</RelativeLayout>\n)',
        lambda m: m.group(1) + FILA, desc="fila de 'No enrutar IPs privadas'")

ACT = f"{JAVA}/ui/activity/TunnelSettingsActivity.kt"
cambiar(ACT, r"(\nimport android\.widget\.Toast\n)",
        r"\1import android.widget.EditText\nimport android.text.InputType\n"
        r"import com.celzero.bravedns.service.HalconPuente\n", desc="imports de la pantalla Red")
cambiar(ACT, r"(    private fun initView\(\) \{\n)", r'''    private fun halconPuenteMostrar() {
        val p = HalconPuente.textoPuertos(this)
        b.halconPuenteDesc.text = if (p.isEmpty()) {
            "Apagado. Deja que otros equipos de la casa se conecten a un servidor de este teléfono."
        } else {
            "Puertos: $p (solo Wi-Fi, solo equipos de tu red; se pasan a 127.0.0.1)"
        }
    }

    private fun halconPuenteDialogo() {
        val campo = EditText(this)
        campo.inputType = InputType.TYPE_CLASS_TEXT
        campo.hint = "8003,8080,3000"
        campo.setText(HalconPuente.textoPuertos(this))
        val pad = (20 * resources.displayMetrics.density).toInt()
        val caja = LinearLayout(this)
        caja.setPadding(pad, pad / 2, pad, 0)
        caja.addView(campo, LinearLayout.LayoutParams(ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.WRAP_CONTENT))
        MaterialAlertDialogBuilder(this, R.style.App_Dialog_NoDim)
            .setTitle("Puertos de la red de casa")
            .setMessage("Halcón escucha estos puertos TCP en el Wi-Fi y pasa cada conexión a 127.0.0.1 del mismo puerto. Solo acepta equipos de tu misma red. Sepáralos con comas; vacío = apagado.")
            .setView(caja)
            .setPositiveButton("Guardar") { _, _ ->
                HalconPuente.guardar(this, campo.text.toString())
                halconPuenteMostrar()
            }
            .setNeutralButton("Apagar") { _, _ ->
                HalconPuente.guardar(this, "")
                halconPuenteMostrar()
            }
            .setNegativeButton("Cancelar", null)
            .show()
    }

\1        halconPuenteMostrar()
''', desc="initView de la pantalla Red")
cambiar(ACT, r"(    private fun setupClickListeners\(\) \{\n)",
        r"\1        b.halconPuenteRl.setOnClickListener { halconPuenteDialogo() }\n",
        desc="setupClickListeners de la pantalla Red")
print("[7] puente de la red de casa (Configurar -> Red -> Puertos de la red de casa)")

print("Listo: codigo preparado para Halcon")
