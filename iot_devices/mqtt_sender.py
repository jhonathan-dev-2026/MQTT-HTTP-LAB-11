# iot_devices/mqtt_sender.py
import paho.mqtt.client as mqtt
import json
import time
import random

# Configuración del Broker Público solicitado en la guía
BROKER = "broker.hivemq.com"
PORT = 1883

def main():
    # Inicializar cliente MQTT utilizando la API moderna v2 exigida por Paho
    client = mqtt.Client(callback_api_version=mqtt.CallbackAPIVersion.VERSION2)
    print(f"[SENSOR] Conectando al Broker de contingencia rural: {BROKER}...")
    client.connect(BROKER, PORT, 60)
    
    estaciones = [1, 2]
    iteracion = 0
    
    # Valores base fijos por estación para simular datos estables (ruido/redundancia)
    valores_base = {1: 45.0, 2: 30.0}
    
    print("\n[SENSOR] Transmisor SMAT-LoRaWAN activo de la Semana 11.")
    print("[SENSOR] Enviando datos redundantes alternados para probar el Filtro Deadband...")
    
    try:
        while True:
            iteracion += 1
            # Seleccionar estación de manera intercalada (Estación 1, luego Estación 2)
            estacion_id = estaciones[iteracion % len(estaciones)]
            
            # 🚨 CORRECCIÓN DE TÓPICO: Añadido '/lecturas' exacto según la guía de la Semana 11
            topic_dinamico = f"fisi/smat/estaciones/{estacion_id}/lecturas"
            
            # ESTRATEGIA DE SIMULACIÓN PARA EVALUACIÓN PERFECTA:
            # Cada 6 iteraciones enviamos un pico alto para romper el filtro del 5%,
            # el resto del tiempo enviamos variaciones mínimas (ruido) para forzar el bloqueo en el Bridge.
            if iteracion % 6 == 0:
                valor_simulado = round(valores_base[estacion_id] * 1.15, 2)  # Variación fuerte (+15%)
                print(f"\n⚡ [SENSOR] >>> Generando un cambio fuerte intencional en Estación {estacion_id} <<<")
            else:
                valor_simulado = round(valores_base[estacion_id] + random.uniform(-0.1, 0.1), 2)  # Ruido mínimo

            payload = {
                "valor": valor_simulado,
                "timestamp": time.time()
            }
            
            mensaje_json = json.dumps(payload)
            client.publish(topic_dinamico, mensaje_json, qos=1)
            print(f"[SENSOR] Transmitido a [{topic_dinamico}] -> {mensaje_json}")
            
            # Envío rápido cada 4 segundos para validar el filtro temporal de 60 segundos
            time.sleep(4)
            
    except KeyboardInterrupt:
        print("\n[SENSOR] Apagando transmisor de telemetría de contingencia...")
    finally:
        client.disconnect()

if __name__ == "__main__":
    main()