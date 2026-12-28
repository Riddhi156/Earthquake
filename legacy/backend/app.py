
from flask import Flask, request, jsonify
from flask_cors import CORS
from datetime import datetime, timedelta, timezone
from pymongo import MongoClient
from twilio.rest import Client as TwilioClient
from public_data import (
    refresh_public_data,
    start_public_data_worker
)
import joblib
import os
import numpy as np
import logging
from dotenv import load_dotenv

# Load variables from backend/.env (if present)
load_dotenv(
    os.path.join(
        os.path.dirname(os.path.abspath(__file__)),
        ".env"
    )
)

# =====================================================
# APPLICATION CONFIGURATION
# =====================================================

app = Flask(__name__)
CORS(app)

logging.basicConfig(level=logging.INFO)

# =====================================================
# MONGODB CONNECTION
# =====================================================

MONGO_URI = os.environ.get(
    "MONGO_URI",
    "mongodb://localhost:27017/"
)

mongo_client = MongoClient(
    MONGO_URI,
    serverSelectionTimeoutMS=5000
)

db = mongo_client["mhews"]

collection = db["sensor_data"]
alerts_collection = db["alerts"]
sms_log_collection = db["sms_log"]

# New public data collections
earthquake_collection = db["public_earthquakes"]
weather_collection = db["public_weather"]

# New physical sensor collection
iot_collection = db["iot_sensors"]

# =====================================================
# TWILIO CONFIGURATION
# =====================================================

TWILIO_ACCOUNT_SID = os.environ.get(
    "TWILIO_ACCOUNT_SID", ""
)

TWILIO_AUTH_TOKEN = os.environ.get(
    "TWILIO_AUTH_TOKEN", ""
)

TWILIO_FROM_NUMBER = os.environ.get(
    "TWILIO_FROM", ""
)

ALERT_RECIPIENTS = [
    os.environ.get("ALERT_PHONE_1", "")
]

twilio_client = None

if (
    TWILIO_ACCOUNT_SID.startswith("AC")
    and TWILIO_AUTH_TOKEN
    and TWILIO_FROM_NUMBER
):
    twilio_client = TwilioClient(
        TWILIO_ACCOUNT_SID,
        TWILIO_AUTH_TOKEN
    )

# =====================================================
# SMS COOLDOWN CONFIGURATION
# =====================================================

SMS_COOLDOWN_MINUTES = {
    "FLOOD": 30,
    "FIRE": 20,
    "AIR": 60,
    "RAIN": 30,
    "RISK_HIGH": 15,
    "MANUAL": 0,
}

# =====================================================
# SENSOR ALERT THRESHOLDS
# =====================================================

THRESHOLDS = {
    "distance": {
        "warn": 100,
        "critical": 50
    },
    "rain_level": {
        "warn": 70,
        "critical": 90
    },
    "air_quality": {
        "warn": 150,
        "critical": 250
    },
    "temperature": {
        "warn": 40,
        "critical": 45
    },
    "soil_moisture": {
        "warn": 80,
        "critical": 95
    }
}

# =====================================================
# LOAD MACHINE LEARNING MODEL
# =====================================================

MODEL_PATH = os.path.join(
    os.path.dirname(os.path.abspath(__file__)),
    "rf_multi_hazard_model.pkl"
)

model = joblib.load(MODEL_PATH)

EXPECTED_FEATURES = model.n_features_in_

print("Model expects features:", EXPECTED_FEATURES)

# =====================================================
# FEATURE ENGINEERING
# =====================================================

def build_feature_vector(sensor_data):

    temperature = sensor_data.get("temperature", 0)
    humidity = sensor_data.get("humidity", 0)
    soil = sensor_data.get("soil_moisture", 0)
    rain = sensor_data.get("rain_level", 0)
    air = sensor_data.get("air_quality", 0)
    distance = sensor_data.get("distance", 0)

    water_level = (soil + rain) / 2

    moisture_index = (
        soil * 0.6 + rain * 0.4
    )

    dryness_index = 100 - moisture_index

    heat_index = temperature + (humidity * 0.1)

    features = [
        temperature,
        humidity,
        soil,
        rain,
        air,
        distance,
        water_level,
        moisture_index,
        dryness_index,
        heat_index
    ]

    while len(features) < EXPECTED_FEATURES:
        features.append(0)

    if len(features) != EXPECTED_FEATURES:
        raise ValueError(
            "Invalid model feature count"
        )

    return features


# =====================================================
# RISK EVALUATION
# =====================================================

def evaluate_risk(sensor_data):

    try:

        features_array = np.array([
            build_feature_vector(sensor_data)
        ])

        prediction = model.predict(
            features_array
        )[0]

        return {
            0: "LOW",
            1: "MEDIUM",
            2: "HIGH"
        }.get(prediction, "UNKNOWN")

    except Exception:

        app.logger.exception(
            "Prediction error"
        )

        return "UNKNOWN"


# =====================================================
# SMS CORE HELPERS
# =====================================================

def _is_on_cooldown(alert_type):

    cooldown_mins = SMS_COOLDOWN_MINUTES.get(
        alert_type, 30
    )

    if cooldown_mins == 0:
        return False

    cutoff = (
        datetime.utcnow()
        - timedelta(minutes=cooldown_mins)
    ).isoformat()

    return sms_log_collection.find_one({
        "alert_type": alert_type,
        "sent_at": {"$gte": cutoff}
    }) is not None


def _log_sms(
    alert_type,
    message,
    recipients,
    sid
):

    sms_log_collection.insert_one({

        "alert_type": alert_type,
        "message": message,
        "recipients": recipients,
        "twilio_sid": sid,

        "sent_at": datetime.utcnow().isoformat()

    })


def send_sms_alert(
    alert_type,
    message,
    recipients=None
):

    if recipients is None:
        recipients = ALERT_RECIPIENTS

    if _is_on_cooldown(alert_type):

        return {
            "sent": False,
            "success": False,
            "reason": "cooldown"
        }

    if twilio_client is None:

        return {
            "sent": False,
            "success": False,
            "reason": "Twilio credentials are not configured"
        }

    recipients = [
        number for number in recipients
        if number and number.startswith("+")
    ]

    if not recipients:

        return {
            "sent": False,
            "success": False,
            "reason": "No valid recipients configured"
        }

    results = []

    try:

        for number in recipients:

            msg = twilio_client.messages.create(

                body=message,

                from_=TWILIO_FROM_NUMBER,

                to=number

            )

            results.append({

                "to": number,
                "sid": msg.sid,
                "status": msg.status

            })

            print(
                f"[SMS] Sent to {number} - SID: {msg.sid}"
            )

        if results:

            _log_sms(
                alert_type,
                message,
                recipients,
                results[-1]["sid"]
            )

            return {

                "sent": True,
                "success": True,
                "count": len(results),
                "results": results

            }

        return {
            "sent": False,
            "success": False,
            "reason": "No messages sent"
        }

    except Exception as e:

        app.logger.exception("Twilio error")

        return {

            "sent": False,
            "success": False,
            "reason": str(e)

        }


# =====================================================
# AUTOMATIC SENSOR SMS ALERTS
# =====================================================

def check_and_send_sensor_sms(
    sensor_data,
    risk
):

    distance = sensor_data.get("distance", 999)
    rain = sensor_data.get("rain_level", 0)
    air = sensor_data.get("air_quality", 0)
    temperature = sensor_data.get("temperature", 0)

    ts = sensor_data.get(
        "timestamp",
        datetime.utcnow().isoformat()
    )

    ts_fmt = ts[:19].replace("T", " ") + " UTC"

    # FLOOD ALERT

    if distance <= THRESHOLDS["distance"]["critical"]:

        send_sms_alert(
            "FLOOD",
            f"HAZARDX CRITICAL FLOOD ALERT\n"
            f"Water sensor: {distance}cm\n"
            f"Immediate safety precautions required.\n"
            f"Time: {ts_fmt}"
        )

    elif distance <= THRESHOLDS["distance"]["warn"]:

        send_sms_alert(
            "FLOOD",
            f"HAZARDX FLOOD WARNING\n"
            f"Water distance: {distance}cm\n"
            f"Monitor water levels.\n"
            f"Time: {ts_fmt}"
        )

    # RAIN ALERT

    if rain >= THRESHOLDS["rain_level"]["critical"]:

        send_sms_alert(
            "RAIN",
            f"HAZARDX HEAVY RAIN ALERT\n"
            f"Rain level: {rain}/100\n"
            f"Monitor flood conditions.\n"
            f"Time: {ts_fmt}"
        )

    elif rain >= THRESHOLDS["rain_level"]["warn"]:

        send_sms_alert(
            "RAIN",
            f"HAZARDX RAIN WARNING\n"
            f"Rain level: {rain}/100\n"
            f"Time: {ts_fmt}"
        )

    # AIR QUALITY ALERT

    if air >= THRESHOLDS["air_quality"]["critical"]:

        send_sms_alert(
            "AIR",
            f"HAZARDX AIR QUALITY ALERT\n"
            f"Air reading: {air}\n"
            f"Time: {ts_fmt}"
        )

    elif air >= THRESHOLDS["air_quality"]["warn"]:

        send_sms_alert(
            "AIR",
            f"HAZARDX AIR QUALITY WARNING\n"
            f"Air reading: {air}\n"
            f"Time: {ts_fmt}"
        )

    # TEMPERATURE ALERT

    if temperature >= THRESHOLDS["temperature"]["critical"]:

        send_sms_alert(
            "FIRE",
            f"HAZARDX EXTREME HEAT ALERT\n"
            f"Temperature: {temperature}C\n"
            f"Time: {ts_fmt}"
        )

    elif temperature >= THRESHOLDS["temperature"]["warn"]:

        send_sms_alert(
            "FIRE",
            f"HAZARDX HEAT WARNING\n"
            f"Temperature: {temperature}C\n"
            f"Time: {ts_fmt}"
        )

    # ML RISK ALERT

    if risk == "HIGH":

        send_sms_alert(
            "RISK_HIGH",
            f"HAZARDX HIGH RISK ALERT\n"
            f"Temperature: {temperature}C\n"
            f"Rain: {rain}\n"
            f"Air: {air}\n"
            f"Time: {ts_fmt}"
        )


# =====================================================
# EXISTING SENSOR DATA ROUTES
# =====================================================

@app.route("/")
def home():

    return jsonify({

        "application": "HazardX",
        "status": "running",
        "version": "2.0"

    })


@app.route("/sensor-data", methods=["POST"])
def receive_sensor_data():

    try:

        data = request.get_json(silent=True)

        if not data:

            return jsonify({
                "error": "No JSON received"
            }), 400

        data["timestamp"] = datetime.utcnow().isoformat()

        risk = evaluate_risk(data)

        data["risk"] = risk

        collection.insert_one(data)

        check_and_send_sensor_sms(
            data,
            risk
        )

        return jsonify({

            "status": "success",
            "risk": risk

        })

    except Exception:

        app.logger.exception(
            "Sensor data error"
        )

        return jsonify({
            "error": "Internal Server Error"
        }), 500


@app.route("/latest-data", methods=["GET"])
def latest_data():

    try:

        latest = collection.find_one(
            sort=[("_id", -1)]
        )

        if latest:

            latest["_id"] = str(latest["_id"])

            return jsonify(latest)

        return jsonify({})

    except Exception:

        app.logger.exception(
            "Latest data error"
        )

        return jsonify({
            "error": "Could not fetch latest data"
        }), 500


# =====================================================
# MANUAL SMS ROUTE
# =====================================================

@app.route("/send-sms", methods=["POST"])
def manual_send_sms():

    try:

        data = request.get_json(silent=True) or {}

        message = data.get(
            "message", ""
        ).strip()

        if not message:

            return jsonify({
                "sent": False,
                "success": False,
                "error": "Message is required"
            }), 400

        recipients = (
            data.get("recipients")
            or ALERT_RECIPIENTS
        )

        result = send_sms_alert(
            "MANUAL",
            message,
            recipients
        )

        return jsonify(result), (
            200 if result["sent"] else 400
        )

    except Exception:

        app.logger.exception(
            "Manual SMS error"
        )

        return jsonify({
            "sent": False,
            "success": False,
            "error": "SMS request failed"
        }), 500


# =====================================================
# SMS AUDIT LOG
# =====================================================

@app.route("/sms-log", methods=["GET"])
def get_sms_log():

    try:

        logs = list(
            sms_log_collection.find()
            .sort("_id", -1)
            .limit(50)
        )

        for log in logs:

            log["_id"] = str(log["_id"])

        return jsonify(logs)

    except Exception:

        app.logger.exception(
            "SMS log error"
        )

        return jsonify({
            "error": "Could not fetch SMS logs"
        }), 500


# =====================================================
# WEEKLY RISK ANALYTICS
# =====================================================

RISK_SCORE_MAP = {
    "LOW": 1,
    "MEDIUM": 2,
    "HIGH": 3,
    "UNKNOWN": 0
}

RISK_LABEL_MAP = {
    1: "LOW",
    2: "MEDIUM",
    3: "HIGH",
    0: "UNKNOWN"
}


@app.route("/weekly-risk", methods=["GET"])
def weekly_risk():

    try:

        today = datetime.utcnow().replace(
            hour=0,
            minute=0,
            second=0,
            microsecond=0
        )

        week_start = today - timedelta(days=6)

        day_buckets = {}

        for i in range(7):

            day = week_start + timedelta(days=i)

            day_buckets[
                day.strftime("%Y-%m-%d")
            ] = {

                "name": day.strftime("%a"),
                "total_score": 0,
                "count": 0

            }

        for doc in collection.find({

            "timestamp": {
                "$gte": week_start.isoformat()
            }

        }):

            try:

                day_key = datetime.fromisoformat(
                    doc["timestamp"]
                ).strftime("%Y-%m-%d")

                score = RISK_SCORE_MAP.get(
                    doc.get("risk", "UNKNOWN"),
                    0
                )

                if day_key in day_buckets:

                    day_buckets[day_key][
                        "total_score"
                    ] += score

                    day_buckets[day_key][
                        "count"
                    ] += 1

            except Exception:

                continue

        result = []

        for i in range(7):

            day_key = (
                week_start + timedelta(days=i)
            ).strftime("%Y-%m-%d")

            bucket = day_buckets[day_key]

            count = bucket["count"]

            avg = (
                bucket["total_score"] / count
                if count > 0 else 0
            )

            result.append({

                "name": bucket["name"],
                "risk": round(avg, 2),

                "risk_label": (
                    RISK_LABEL_MAP.get(
                        round(avg), "NONE"
                    )
                    if count > 0 else "NONE"
                ),

                "count": count

            })

        return jsonify(result)

    except Exception:

        app.logger.exception(
            "Weekly risk error"
        )

        return jsonify({
            "error": "Could not fetch weekly risk data"
        }), 500


# =====================================================
# ALERT MANAGEMENT
# =====================================================

def severity_order(severity):

    return {
        "Critical": 0,
        "High": 1,
        "Moderate": 2,
        "Low": 3
    }.get(severity, 4)


@app.route("/alerts", methods=["GET"])
def get_alerts():

    try:

        docs = list(
            alerts_collection.find()
            .sort("_id", -1)
            .limit(100)
        )

        for doc in docs:

            doc["_id"] = str(doc["_id"])

        docs.sort(key=lambda d: (

            0 if d.get("status") == "Active" else 1,

            severity_order(
                d.get("severity", "")
            )

        ))

        return jsonify(docs)

    except Exception:

        app.logger.exception(
            "Alerts GET error"
        )

        return jsonify({
            "error": "Could not fetch alerts"
        }), 500


@app.route("/alerts", methods=["POST"])
def create_alert():

    try:

        data = request.get_json(silent=True)

        if not data:

            return jsonify({
                "error": "No JSON received"
            }), 400

        for field in [
            "type",
            "severity",
            "location",
            "message"
        ]:

            if not data.get(field):

                return jsonify({
                    "error": f"Missing field: {field}"
                }), 400

        count = alerts_collection.count_documents({})

        year = datetime.utcnow().year

        alert_id = (
            f"AL-{year}-{str(count + 1).zfill(3)}"
        )

        alert = {

            "id": alert_id,
            "type": data["type"],
            "severity": data["severity"],
            "location": data["location"],
            "message": data["message"],
            "channels": data.get("channels", []),
            "status": "Active",
            "timestamp": datetime.utcnow().isoformat()

        }

        result = alerts_collection.insert_one(alert)

        alert["_id"] = str(result.inserted_id)

        if "SMS" in alert.get("channels", []):

            sms_body = (

                f"HAZARDX ALERT "
                f"[{alert['severity'].upper()}]\n"

                f"Type: {alert['type']}\n"

                f"Location: {alert['location']}\n"

                f"{alert['message'][:100]}\n"

                f"Reference: {alert_id}"

            )

            alert["sms_result"] = send_sms_alert(
                "MANUAL",
                sms_body
            )

        return jsonify(alert), 201

    except Exception:

        app.logger.exception(
            "Alert creation error"
        )

        return jsonify({
            "error": "Could not create alert"
        }), 500


@app.route("/alerts/<alert_id>/resolve", methods=["PATCH"])
def resolve_alert(alert_id):

    try:

        result = alerts_collection.update_one(

            {"id": alert_id},

            {
                "$set": {
                    "status": "Resolved",
                    "resolved_at": datetime.utcnow().isoformat()
                }
            }

        )

        if result.matched_count == 0:

            return jsonify({
                "error": "Alert not found"
            }), 404

        return jsonify({

            "success": True,
            "id": alert_id

        })

    except Exception:

        app.logger.exception(
            "Resolve alert error"
        )

        return jsonify({
            "error": "Could not resolve alert"
        }), 500


@app.route("/alerts/<alert_id>", methods=["DELETE"])
def delete_alert(alert_id):

    try:

        result = alerts_collection.delete_one({
            "id": alert_id
        })

        if result.deleted_count == 0:

            return jsonify({
                "error": "Alert not found"
            }), 404

        return jsonify({
            "success": True
        })

    except Exception:

        app.logger.exception(
            "Delete alert error"
        )

        return jsonify({
            "error": "Could not delete alert"
        }), 500


# =====================================================
# HAZARDX PUBLIC DATA API ROUTES
# =====================================================

@app.route("/api/public/health", methods=["GET"])
def public_data_health():

    return jsonify({

        "status": "online",
        "application": "HazardX",
        "sources": [
            "USGS",
            "OPEN_METEO"
        ],
        "monitoring": "GLOBAL"

    })


# -----------------------------------------------------
# PUBLIC DATA SUMMARY
# -----------------------------------------------------

@app.route("/api/public/summary", methods=["GET"])
def public_data_summary():

    try:

        latest_earthquakes = list(

            earthquake_collection.find(
                {},
                {"_id": 0}
            ).sort(
                "event_time", -1
            ).limit(10)

        )

        latest_weather = list(

            weather_collection.find(
                {},
                {"_id": 0}
            ).sort(
                "fetched_at_utc", -1
            ).limit(10)

        )

        return jsonify({

            "success": True,

            "earthquake_count":
                earthquake_collection.count_documents({}),

            "weather_count":
                weather_collection.count_documents({}),

            "latest_earthquakes":
                latest_earthquakes,

            "latest_weather":
                latest_weather

        })

    except Exception:

        app.logger.exception(
            "Public summary error"
        )

        return jsonify({

            "success": False,
            "error": "Could not fetch public data summary"

        }), 500


# -----------------------------------------------------
# GLOBAL EARTHQUAKE EVENTS
# -----------------------------------------------------

@app.route("/api/public/events", methods=["GET"])
def public_earthquake_events():

    try:

        limit = min(
            max(
                request.args.get(
                    "limit", 50, type=int
                ),
                1
            ),
            200
        )

        events = list(

            earthquake_collection.find(
                {},
                {"_id": 0}
            ).sort(
                "event_time", -1
            ).limit(limit)

        )

        return jsonify({

            "success": True,
            "count": len(events),
            "events": events

        })

    except Exception:

        app.logger.exception(
            "Earthquake events error"
        )

        return jsonify({

            "success": False,
            "error": "Could not fetch earthquake events"

        }), 500


# -----------------------------------------------------
# WEATHER OBSERVATIONS
# -----------------------------------------------------

@app.route("/api/public/weather", methods=["GET"])
def public_weather_observations():

    try:

        limit = min(
            max(
                request.args.get(
                    "limit", 50, type=int
                ),
                1
            ),
            200
        )

        observations = list(

            weather_collection.find(
                {},
                {"_id": 0}
            ).sort(
                "fetched_at_utc", -1
            ).limit(limit)

        )

        return jsonify({

            "success": True,
            "count": len(observations),
            "observations": observations

        })

    except Exception:

        app.logger.exception(
            "Weather observations error"
        )

        return jsonify({

            "success": False,
            "error": "Could not fetch weather observations"

        }), 500


# -----------------------------------------------------
# MANUAL PUBLIC DATA REFRESH
# -----------------------------------------------------

@app.route("/api/public/refresh", methods=["POST"])
def manual_public_refresh():

    try:

        result = refresh_public_data(db)

        return jsonify(result)

    except Exception:

        app.logger.exception(
            "Manual public refresh failed"
        )

        return jsonify({

            "success": False,
            "error": "Public data refresh failed"

        }), 500


# =====================================================
# PHYSICAL IOT SENSOR API
# =====================================================

@app.route("/api/iot/sensor-data", methods=["POST"])
def receive_iot_sensor_data():

    try:

        data = request.get_json(silent=True)

        if not data:

            return jsonify({
                "success": False,
                "error": "No JSON received"
            }), 400

        device_id = data.get("device_id")

        if not device_id:

            return jsonify({
                "success": False,
                "error": "device_id is required"
            }), 400

        # Require a device API key.
        expected_key = os.environ.get(
            "IOT_API_KEY", ""
        )

        provided_key = request.headers.get(
            "X-API-Key", ""
        )

        if (
            not expected_key
            or provided_key != expected_key
        ):

            return jsonify({
                "success": False,
                "error": "Unauthorized device"
            }), 401

        allowed_fields = [
            "temperature",
            "humidity",
            "soil_moisture",
            "rain_level",
            "air_quality",
            "distance"
        ]

        sensor_data = {
            field: data[field]
            for field in allowed_fields
            if field in data
        }

        if not sensor_data:

            return jsonify({
                "success": False,
                "error": "No sensor readings supplied"
            }), 400

        for field, value in sensor_data.items():

            if (
                isinstance(value, bool)
                or not isinstance(value, (int, float))
                or not np.isfinite(value)
            ):

                return jsonify({
                    "success": False,
                    "error": f"Invalid reading: {field}"
                }), 400

        timestamp = datetime.now(
            timezone.utc
        ).isoformat()

        record = {

            "device_id": device_id,
            **sensor_data,
            "timestamp": timestamp,
            "source": "IOT"

        }

        risk = "UNKNOWN"

        # Run the existing model only when all six
        # original sensor fields are available.
        required_fields = [
            "temperature",
            "humidity",
            "soil_moisture",
            "rain_level",
            "air_quality",
            "distance"
        ]

        if all(
            field in sensor_data
            for field in required_fields
        ):

            risk = evaluate_risk(record)

        record["risk"] = risk

        iot_collection.insert_one(record)

        collection.insert_one(record.copy())

        check_and_send_sensor_sms(
            record,
            risk
        )

        return jsonify({

            "success": True,
            "device_id": device_id,
            "risk": risk,
            "timestamp": timestamp

        }), 201

    except Exception:

        app.logger.exception(
            "IoT ingestion error"
        )

        return jsonify({

            "success": False,
            "error": "IoT ingestion failed"

        }), 500


# -----------------------------------------------------
# IOT DEVICE LIST
# -----------------------------------------------------

@app.route("/api/iot/devices", methods=["GET"])
def get_iot_devices():

    try:

        devices = list(

            iot_collection.aggregate([

                {
                    "$sort": {
                        "_id": -1
                    }
                },

                {
                    "$group": {
                        "_id": "$device_id",
                        "last_reading": {
                            "$first": "$$ROOT"
                        }
                    }
                }

            ])

        )

        result = []

        for device in devices:

            reading = device["last_reading"]

            result.append({

                "device_id": device["_id"],

                "last_reading": {
                    key: value
                    for key, value in reading.items()
                    if key != "_id"
                }

            })

        return jsonify({

            "success": True,
            "count": len(result),
            "devices": result

        })

    except Exception:

        app.logger.exception(
            "IoT devices error"
        )

        return jsonify({

            "success": False,
            "error": "Could not fetch devices"

        }), 500


# =====================================================
# START BACKGROUND PUBLIC DATA COLLECTION
# =====================================================

if __name__ == "__main__":

    try:

        mongo_client.admin.command("ping")

        print("[MongoDB] Connection successful")

    except Exception:

        print(
            "[MongoDB] Connection failed. "
            "Check whether MongoDB is running."
        )

        raise

    print("[HazardX] Starting public data collection...")

    start_public_data_worker(db)

    print("[HazardX] Public data worker started.")

    app.run(

        host="0.0.0.0",

        port=5000,

        debug=False,

        use_reloader=False

    )
