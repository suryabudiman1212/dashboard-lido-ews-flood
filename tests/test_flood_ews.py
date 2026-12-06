"""Unit tests untuk modul inti EWS Banjir Kampung Tambakan — Danau Lido."""
import unittest

from config import RAINFALL_PERCENTILES
from flood_risk import classify_rain_percentile, hitung_risiko_banjir
from telegram_service import format_flood_alert, handle_telegram_command
from weather_fusion import fuse_weather_sources


class TestFloodEWS(unittest.TestCase):
    def test_latest_percentiles(self):
        self.assertEqual(RAINFALL_PERCENTILES["P75"], 20.4)
        self.assertEqual(RAINFALL_PERCENTILES["P90"], 46.475)
        self.assertEqual(RAINFALL_PERCENTILES["P95"], 71.9)
        self.assertEqual(RAINFALL_PERCENTILES["P98"], 90.12)
        self.assertEqual(RAINFALL_PERCENTILES["P99"], 95.2475)

    def test_classify_rain_percentile(self):
        self.assertEqual(classify_rain_percentile(0.0)["band"], "0 mm")
        self.assertEqual(classify_rain_percentile(25.0)["band"], "P75–P90")
        self.assertEqual(classify_rain_percentile(75.0)["band"], "P95–P98")
        self.assertEqual(classify_rain_percentile(91.0)["band"], "P98–P99")
        self.assertEqual(classify_rain_percentile(96.0)["band"], "> P99")

    def test_flood_risk_levels(self):
        r_norm = hitung_risiko_banjir(rain_now=2.0, rain_24h=5.0, tma_cm=550.0, delta_tma_cm=0.0)
        self.assertEqual(r_norm["level"], "NORMAL")

        r_waspada = hitung_risiko_banjir(rain_now=72.5, rain_24h=30.0, tma_cm=555.0, delta_tma_cm=5.0)
        self.assertEqual(r_waspada["level"], "WASPADA")

        r_siaga = hitung_risiko_banjir(rain_now=91.0, rain_24h=95.0, tma_cm=605.0, delta_tma_cm=22.0)
        self.assertIn(r_siaga["level"], ("SIAGA", "AWAS"))

        r_awas = hitung_risiko_banjir(rain_now=96.0, rain_24h=110.0, tma_cm=625.0, delta_tma_cm=35.0)
        self.assertEqual(r_awas["level"], "AWAS")

    def test_weather_fusion_and_owm_verification(self):
        aws_snap = {"aws": {"data": {"temperature": 26.0, "humidity": 85.0, "rain_rate": 12.0, "wind_speed": 2.0, "pressure": 956.0}}}
        owm = {"main": {"temp": 26.5, "humidity": 82.0, "pressure": 1010.0}, "wind": {"speed": 2.5}, "rain": {"1h": 10.0}}
        fused = fuse_weather_sources(aws_snap, owm, None, None)
        self.assertEqual(fused["verification"]["status"], "Terverifikasi Akurat")
        self.assertIn("AWS-LIDO-01", fused["sources_active"])
        self.assertIn("OpenWeatherMap", fused["sources_active"])

    def test_telegram_commands_and_alert_format(self):
        risiko = hitung_risiko_banjir(rain_now=96.0, tma_cm=622.0, delta_tma_cm=25.0)
        fused = {"temp": 24.5, "humidity": 92.0, "rain_1h": 96.0, "wind_speed": 4.2, "pressure": 955.0, "bmkg_desc": "Hujan Lebat", "verification": {"status": "Terverifikasi Akurat"}}
        snap = {"tma_cm": 622.0, "delta_tma_1h": 14.0, "delta_tma_3h": 25.0, "delta_tma_24h": 32.0, "awq1": {"data": {"water_temperature": 27.1, "ph": 7.3, "do": 6.2, "ec": 150.0}}}
        alert_msg = format_flood_alert(risiko, fused, snap)
        self.assertIn("AWAS", alert_msg)
        self.assertIn("622.0 cm", alert_msg)
        self.assertIn("&gt; P99", alert_msg)
        r_low = hitung_risiko_banjir(rain_now=0.3)
        msg_low = format_flood_alert(r_low, fused, {"awq1_online": False})
        self.assertIn("&lt; P75", msg_low)
        reply_tma = handle_telegram_command(12345, "/tma", risiko, fused, snap)
        self.assertIn("622.0 cm", reply_tma)


if __name__ == "__main__":
    unittest.main()
