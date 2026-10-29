# Third-party notices

## Bundled in this repository

| Component | Path | License |
|---|---|---|
| [Chart.js](https://www.chartjs.org/) | `web/vendor/chart.umd.min.js` | MIT — Copyright (c) Chart.js Contributors |
| [Leaflet 1.9.4](https://leafletjs.com/) | `web/vendor/leaflet.js`, `web/vendor/leaflet.css` | BSD-2-Clause — Copyright (c) 2010-2023 Vladimir Agafonkin, (c) 2010-2011 CloudMade |
| [Sofia Sans](https://github.com/lettersoup/Sofia-Sans) (subset) | `web/vendor/fonts/*.woff2` | SIL Open Font License 1.1 — see `web/vendor/fonts/OFL.txt` |

### MIT License (Chart.js)

```
Permission is hereby granted, free of charge, to any person obtaining a copy of this software and
associated documentation files (the "Software"), to deal in the Software without restriction,
including without limitation the rights to use, copy, modify, merge, publish, distribute,
sublicense, and/or sell copies of the Software, and to permit persons to whom the Software is
furnished to do so, subject to the following conditions:

The above copyright notice and this permission notice shall be included in all copies or
substantial portions of the Software.

THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR IMPLIED, INCLUDING BUT
NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY, FITNESS FOR A PARTICULAR PURPOSE AND
NONINFRINGEMENT. IN NO EVENT SHALL THE AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES
OR OTHER LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM, OUT OF OR IN
CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE SOFTWARE.
```

### BSD 2-Clause License (Leaflet)

```
Redistribution and use in source and binary forms, with or without modification, are permitted
provided that the following conditions are met:

1. Redistributions of source code must retain the above copyright notice, this list of
   conditions and the following disclaimer.
2. Redistributions in binary form must reproduce the above copyright notice, this list of
   conditions and the following disclaimer in the documentation and/or other materials provided
   with the distribution.

THIS SOFTWARE IS PROVIDED BY THE COPYRIGHT HOLDERS AND CONTRIBUTORS "AS IS" AND ANY EXPRESS OR
IMPLIED WARRANTIES, INCLUDING, BUT NOT LIMITED TO, THE IMPLIED WARRANTIES OF MERCHANTABILITY AND
FITNESS FOR A PARTICULAR PURPOSE ARE DISCLAIMED. IN NO EVENT SHALL THE COPYRIGHT HOLDER OR
CONTRIBUTORS BE LIABLE FOR ANY DIRECT, INDIRECT, INCIDENTAL, SPECIAL, EXEMPLARY, OR CONSEQUENTIAL
DAMAGES (INCLUDING, BUT NOT LIMITED TO, PROCUREMENT OF SUBSTITUTE GOODS OR SERVICES; LOSS OF USE,
DATA, OR PROFITS; OR BUSINESS INTERRUPTION) HOWEVER CAUSED AND ON ANY THEORY OF LIABILITY, WHETHER
IN CONTRACT, STRICT LIABILITY, OR TORT (INCLUDING NEGLIGENCE OR OTHERWISE) ARISING IN ANY WAY OUT OF
THE USE OF THIS SOFTWARE, EVEN IF ADVISED OF THE POSSIBILITY OF SUCH DAMAGE.
```

## Installed at runtime (not bundled)

Key dependencies from `requirements.txt` and their licenses. Check each project for current terms.

| Package | License |
|---|---|
| ultralytics (YOLO11) | **AGPL-3.0** (Enterprise licence available from Ultralytics) |
| fast-alpr | MIT |
| PyTorch / torchvision | BSD-3-Clause |
| onnxruntime, onnx | MIT / Apache-2.0 |
| FastAPI, uvicorn, pydantic, httpx | MIT / BSD-3-Clause |
| OpenCV (opencv-python) | Apache-2.0 / MIT |
| reportlab | BSD |
| PyMuPDF (tests only) | AGPL-3.0 |
| go2rtc (optional, downloaded on demand) | MIT |

Map data in the quick-setup wizard comes from © [OpenStreetMap](https://www.openstreetmap.org/copyright)
contributors (ODbL).
