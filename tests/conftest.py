"""Kopīgā testu vide (visiem testu moduļiem).

OpenCV 5 (Windows, paralēlā sistēma "Concurrency") kopā ar torch: ja torch ir ielādēts, OpenCV
paralēlie izsaukumi (resize, cvtColor, warpPerspective, GaussianBlur …) jebkurā pavedienā met
"Unknown C++ exception" (reproducēts: tikai `import torch` + cv2.resize 1920×1080). Produkcijā to
novērš ultralytics, kas importējot izsauc cv2.setNumThreads(0). Testos torch ielādējas jau kolekcijas
laikā (test_attributes) bez ultralytics, tāpēc rezultāts bija atkarīgs no testu secības
(test_training synth.warpPerspective). Iestatām to pašu, ko produkcija, pirms jebkura testu moduļa.
"""
import cv2

cv2.setNumThreads(0)
