# ExamGuard - Digital Image Processing Algorithms

Code: `backend/image_processing/detector.py` (measurements) and `rules.py` (event decisions).
Every frame is first **resized** to 320 px wide (`cv2.resize`, `INTER_AREA`) to save CPU; boxes are returned as fractions of the frame so they scale back to any size.

## 1. Grayscale conversion
- **Definition:** replace each BGR pixel by one intensity value, `Y = 0.299R + 0.587G + 0.114B`.
- **Purpose:** face detection and motion do not need colour; one channel is 3x cheaper and less sensitive to colour noise.
- **Input:** colour frame (H x W x 3). **Output:** grey image (H x W).
- **Steps:** `cv2.cvtColor(frame, COLOR_BGR2GRAY)`.
- **Used in:** the start of both the face pipeline and the motion pipeline.

## 2. Gaussian blur
- **Definition:** convolution with a Gaussian kernel that averages each pixel with its neighbours, weighting near pixels more.
- **Purpose:** suppress sensor noise so noise is not mistaken for faces or motion.
- **Input:** grey image. **Output:** smoothed grey image.
- **Steps:** `GaussianBlur(gray, (3,3))` for face detection (light, to keep facial detail); `GaussianBlur(gray, (15,15))` for motion (strong, to ignore fine noise).
- **Used in:** both pipelines.

## 3. Histogram equalisation
- **Definition:** remap grey levels so the histogram is spread over the full range, increasing contrast.
- **Purpose:** make detection more tolerant of dim or washed-out lighting.
- **Input:** blurred grey image. **Output:** contrast-normalised image.
- **Steps:** `cv2.equalizeHist`.
- **Used in:** face detection only (not motion, where it would amplify noise).

## 4. Haar Cascade face detection
- **Definition:** a classifier trained on many face and non-face images. It slides a window over the image at several scales and evaluates Haar-like features (differences between sums of pixels in adjacent rectangles) using a cascade of stages that rejects non-faces quickly.
- **Purpose:** count faces and locate them.
- **Input:** equalised grey image. **Output:** a list of boxes (x, y, w, h).
- **Steps:** `detectMultiScale(scaleFactor=1.1, minNeighbors=6, minSize=36px)`; overlapping boxes (IoU >= 0.35) are merged, keeping the larger. If no frontal face is found, the profile cascade is tried on the image and on its mirror image; a hit means "head turned left/right".
- **Used in:** counts for *No face*, *Absent*, *Multiple faces*; box position for head tracking; boxes drawn on the preview and on evidence images.
- **Tuning:** higher `minNeighbors` = fewer false faces, more misses (setting "Haar min neighbours").

## 5. ROI / head-position analysis
- **Definition:** region-of-interest analysis: examine only a chosen part of the image. Here the central region is the "safe zone".
- **Purpose:** estimate whether the head stays in front of the screen.
- **Input:** the face box. **Output:** a position label: centre, left, right, up, down, turned_left/right, multiple, none.
- **Steps:** (1) face centre = box centre / frame size; (2) smooth it with an exponential moving average (`0.5*new + 0.5*old`) to reduce jitter; (3) compare with edge margins (default 28% horizontally, 22% vertically); (4) the rule engine requires two consecutive readings before changing state, then counts centre-to-edge transitions and how long the head stays near an edge.
- **Used in:** *Head Away From Screen* and *Repeated Head Movement*.
- **Limitation:** this is **head position in the frame, not gaze.** Eye movement and small head rotations are not measured.

## 6. Frame differencing
- **Definition:** subtract two consecutive frames; pixels that change a lot are moving.
- **Purpose:** detect movement without knowing what moved.
- **Input:** previous and current blurred grey frames. **Output:** a grey difference image.
- **Steps:** `cv2.absdiff(prev, current)`. If the mean brightness jumped by more than 20 levels (camera auto-exposure) the frame is skipped as a lighting change.
- **Used in:** the motion pipeline.

## 7. Thresholding
- **Definition:** convert a grey image to binary: pixels above a threshold become 255, others 0.
- **Purpose:** keep only significant changes.
- **Input:** difference image. **Output:** binary mask.
- **Steps:** `cv2.threshold(diff, 25, 255, THRESH_BINARY)` (value editable in settings).
- **Used in:** the motion pipeline.

## 8. Morphological operations
- **Definition:** shape-based operations on binary images using a structuring element (here a 5x5 ellipse). *Opening* = erosion then dilation (removes tiny specks); *dilation* grows white regions (joins nearby fragments).
- **Purpose:** clean the mask so isolated noise does not count and one moving object becomes one region.
- **Input:** binary mask. **Output:** cleaned mask.
- **Steps:** `morphologyEx(MORPH_OPEN)` then `dilate(iterations=2)`.
- **Used in:** the motion pipeline.

## 9. Contour detection and motion percentage
- **Definition:** contours are outlines of connected white regions.
- **Purpose:** measure how much of the frame is moving and where.
- **Input:** cleaned mask. **Output:** list of regions, changed-pixel percentage.
- **Steps:** `findContours(RETR_EXTERNAL)`; ignore contours smaller than 0.15% of the frame; sum the remaining areas; `motion % = changed area / frame area * 100`. Bounding boxes are drawn on the teacher preview.
- **Used in:** *Excessive Motion* (default: >= 12% for 1.5 s).

## 10. Rule engine (temporal logic, not an image operation)
Raw per-frame results flicker, so `EventRuleEngine` adds: **grace periods** (a condition must last N seconds), **debouncing** (two consecutive readings), **cooldowns** (no repeat of the same event type for N seconds) and a **status** (normal / warning / suspicious). It is a plain state machine driven by (measurements, time), which is why it can be tested with an injected clock.

## 11. Evidence capture
When an event fires, the current frame is saved unmodified as a JPEG (`data/evidence/session_<id>/...jpg`) and a second copy with face boxes, motion boxes, the event label, measurements and timestamp drawn on it (`..._annotated.jpg`). Both paths are stored in `evidence_screenshots` linked to the event. The frame is the real captured image, never generated.
