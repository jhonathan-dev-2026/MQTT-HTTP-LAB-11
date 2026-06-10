# iot_devices/mqtt_bridge.py
import time
import json
import threading
import sys
import requests
import paho.mqtt.client as mqtt

# CONFIGURACIÓN DEL ENTORNO DE INGENIERÍA - SEMANA 11
BROKER = "broker.hivemq.com"
PORT = 1883
# Tópico exacto con el wildcard '+' para capturar dinámicamente el ID de la estación
TOPIC_COMODIN = "fisi/smat/estaciones/+/lecturas"
API_URL = "http://localhost:8000/lecturas/"

# Token JWT de administrador para la ingesta en la API Cloud
TOKEN_JWT = "eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9..."  

# ==============================================================================
# ESTRUCTURAS DE MEMORIA LOCAL (CACHE Y RESILIENCIA)
# ==============================================================================
# last_seen: Monitoreo de tiempo de vida (Keep-Alive)
last_seen = {}

# cache_estaciones: Registro local para el algoritmo Deadband Filter
# Estructura: { estacion_id: {"ultimo_valor": float, "ultimo_timestamp": float} }
cache_estaciones = {}

def check_deadlines():
    """
    Hilo asíncrono de fondo (Resiliencia): Monitorea si los nodos LoRaWAN remotos
    pierden conectividad en zonas rurales sin cobertura 4G/Wi-Fi.
    """
    print("[MONITOR] Hilo asíncrono de Keep-Alive iniciado de forma persistente.")
    while True:
        current_time = time.time()
        for estacion_id, ultimo_timestamp in list(last_seen.items()):
            # Alerta industrial: 30 segundos sin transmisiones de ningún tipo
            if current_time - ultimo_timestamp > 30:
                print(f"\n🚨 [ALERTA DE RESILIENCIA] ¡Estación {estacion_id} está OFFLINE!")
                print(f"   [ACCION] Notificando falla de enlace LoRaWAN al Backend...")
                del last_seen[estacion_id]
        time.sleep(5)

def on_connect(client, userdata, flags, rc, properties):
    if rc == 0:
        print("\n✅ [BRIDGE] Conexión establecida con el Broker MQTT de forma exitosa.")
        client.subscribe(TOPIC_COMODIN)
        print(f"📡 [BRIDGE] Escuchando transmisiones en el tópico: {TOPIC_COMODIN}")
    else:
        print(f"❌ [CRÍTICO] Error de enlace de red MQTT. Código de retorno: {rc}")
        sys.exit(1)

def on_message(client, userdata, msg):
    try:
        # 1. Decodificar el flujo binario crudo proveniente de la red (UTF-8)
        raw_payload = msg.payload.decode("utf-8")
        payload = json.loads(raw_payload)
        
        # 2. Extracción dinámica del Identificador de la Estación desde la estructura del tópico
        # Ejemplo: "fisi/smat/estaciones/5/lecturas" -> split('/') -> índice 3 extrae el "5"
        topic_parts = msg.topic.split('/')
        estacion_id = int(topic_parts[3])
        nuevo_valor = float(payload["valor"])
        ahora = time.time()
        
        print(f"\n📩 [MQTT INGRESO] Telemetría recibida de Estación [{estacion_id}]: {nuevo_valor} cm")

        # Actualizar marcador de vida Keep-Alive de forma inmediata
        last_seen[estacion_id] = ahora

        # ==============================================================================
        # ALGORITMO: FILTRO POR UMBRAL DE CAMBIO (DEADBAND FILTER 5% / 60 SEGUNDOS)
        # ==============================================================================
        enviar_a_api = False
        motivo_envio = ""

        if estacion_id not in cache_estaciones:
            # Caso A: Primer registro del nodo, pasa directo para inicializar el backend
            enviar_a_api = True
            motivo_envio = "Inicialización de caché local para nueva estación."
        else:
            datos_previos = cache_estaciones[estacion_id]
            ultimo_valor = datos_previos["ultimo_valor"]
            ultimo_ts = datos_previos["ultimo_timestamp"]
            
            # Calcular delta porcentual absoluto respecto al último dato persistido
            if ultimo_valor != 0:
                variacion_porcentual = abs(nuevo_valor - ultimo_valor) / ultimo_valor
            else:
                variacion_porcentual = 1.0 if nuevo_valor != 0 else 0.0

            # Condición 1: Variación métrica mayor o igual al 5%
            if variacion_porcentual >= 0.05:
                enviar_a_api = True
                motivo_envio = f"Variación significativa detectada: {round(variacion_porcentual * 100, 2)}% >= 5%"
            
            # Condición 2: Ventana de tiempo de resguardo (60 segundos) expirada
            elif (ahora - ultimo_ts) >= 60.0:
                enviar_a_api = True
                motivo_envio = f"Ventana temporal expirada ({round(ahora - ultimo_ts, 1)}s). Reporte mínimo de vida."

        # ==============================================================================
        # INGESTA FILTRADA HACIA EL CLOUD (HTTP REST POST)
        # ==============================================================================
        if enviar_a_api:
            print(f"   🚀 [FILTRO APERTO] Transmitiendo al Cloud. Motivo: {motivo_envio}")
            
            # Formatear carga útil para cumplir estrictamente con el esquema Pydantic
            data_to_send = {
                "valor": nuevo_valor,
                "estacion_id": estacion_id
            }

            headers = {
                "Content-Type": "application/json",
                "Authorization": f"Bearer {TOKEN_JWT}"
            }
            
            try:
                response = requests.post(API_URL, json=data_to_send, headers=headers, timeout=5)
                if response.status_code in [200, 201]:
                    print(f"   💾 [DB SINCRONIZADA] Ingesta exitosa en SQLite para nodo {estacion_id}.")
                    
                    # Actualizar caché local únicamente tras una persistencia exitosa en la API
                    cache_estaciones[estacion_id] = {
                        "ultimo_valor": nuevo_valor,
                        "ultimo_timestamp": ahora
                    }
                else:
                    print(f"   ⚠️ [API ERROR] Servidor rechazó el paquete ({response.status_code}): {response.text}")
            except requests.exceptions.ConnectionError:
                print(f"   ❌ [HTTP ERROR] Imposible conectar con FastAPI en {API_URL}. ¿Servidor apagado?")
        else:
            # Bloqueo del dato redundante: Optimización de base de datos y ancho de banda
            tiempo_para_forzar = round(60.0 - (ahora - cache_estaciones[estacion_id]["ultimo_timestamp"]), 1)
            print(f"   🛑 [FILTRO EDGE ACTIVADO] Datos redundantes mitigados en memoria local.")
            print(f"      Permaneciendo en escucha. Reporte periódico obligatorio en: {tiempo_para_forzar}s")

    except KeyError as e:
        print(f"   ❌ [ESQUEMA ERROR] Falta la clave obligatoria {e} en el payload MQTT.")
    except ValueError:
        print("   ❌ [CASTEO ERROR] Conversión numérica fallida en los parámetros del payload.")
    except Exception as e:
        print(f"   ❌ [CRÍTICO] Error inesperado en el procesamiento del middleware: {e}")

def main():
    # Inicialización del demonio de monitoreo paralelo
    monitor_thread = threading.Thread(target=check_deadlines, daemon=True)
    monitor_thread.start()

    # Configuración del cliente MQTT bajo la API v2 nativa de Paho
    cliente = mqtt.Client(callback_api_version=mqtt.CallbackAPIVersion.VERSION2)
    cliente.on_connect = on_connect
    cliente.on_message = on_message

    print("🚀 [SISTEMA] Inicializando Middleware Daemon de Acoplamiento SMAT...")
    try:
        cliente.connect(BROKER, PORT, 60)
        cliente.loop_forever()
    except KeyboardInterrupt:
        print("\n🛑 Middleware Daemon detenido por comando del administrador.")

if __name__ == "__main__":
    main()