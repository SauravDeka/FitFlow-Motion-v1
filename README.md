# FitFlow Motion

**Real-Time Yoga and Meditation Assistance System**

FitFlow Motion is a browser-based project that uses a webcam and computer vision to support yoga and meditation practice. It estimates body landmarks, provides posture guidance during sessions, and creates reports from session activity.

## Live demo

[Open FitFlow Motion](https://fitflow-motion-v1.onrender.com)

The demo runs on Render’s free tier, so startup and live tracking may be slower. Results can also vary with camera position, lighting, and visibility.

## Project demonstration

[Watch the FitFlow Motion recorded demo videos](https://drive.google.com/drive/folders/1Q5vKtKXlZqp4NxWngPtXHSGYkE0CqbLx?usp=sharing)

## How the technology works

The system follows this process:

**Webcam captures video → MediaPipe estimates body landmarks → the app checks posture rules → the page displays guidance and session results.**

### Webcam and browser

The browser asks the user for permission to access the webcam. It captures video frames, which are individual images from the live video.

### Flask and Socket.IO

Flask runs the web application. Socket.IO sends camera frames from the browser to the application and returns tracking updates so the page can respond during a session.

### OpenCV

OpenCV prepares camera frames for pose tracking. It is an image-processing library. It does not decide whether a posture is correct by itself.

### MediaPipe Pose Landmarker Full model

FitFlow Motion uses the **MediaPipe Pose Landmarker Full model** for pose estimation. It processes camera frames and estimates 33 body landmarks, including the shoulders, elbows, hips, knees, and ankles. The application uses these estimated landmarks to calculate selected joint angles and evaluate posture rules.

The model’s estimates can be affected by camera position, lighting, and body parts being hidden or outside the frame.

### Joint angles and posture rules

The application uses selected landmarks to estimate joint angles. For example, it uses the hip, knee, and ankle to estimate the knee angle, with the knee as the middle point. It checks the angle and other selected landmark positions against rules for the current posture.

During yoga, the session advances when the required checks stay within the app’s accepted range for the required hold time. During meditation, the system monitors visible posture landmarks and movement over time.

### Feedback and reports

The browser displays the pose overlay and session guidance. Breathwork includes an animated guide timed to the inhale and exhale phases. After a session, FitFlow Motion creates a report from the session information recorded by the application.

### LLM voice coaching

For supported coaching events, FitFlow Motion sends the event and posture context to the `openai/gpt-oss-120b` model through the Groq API. The generated text is converted to speech with Microsoft Edge Text-to-Speech and sent to the browser for playback. Some short, rule-based posture cues are spoken directly without LLM-generated text.

Groq-powered coaching requires a `GROQ_API_KEY` environment variable.

## Features

### Guided yoga

- Follow the current posture in a guided sequence.
- View estimated body landmarks and joint angles during tracking.
- Hold a posture within the app’s accepted range to advance through the sequence.
- Review completed sessions and download a PDF report.

### Meditation

- Choose **Silent Sit** for a quiet session with posture monitoring.
- Choose **Breathwork** to follow an animated breathing guide.
- Select a session duration and optional background music.
- Review session tracking information in the meditation report.

### Session history

Users can revisit saved sessions through the history pages. Reports summarize information captured during a session, such as completed yoga postures, tracking coverage, and observed meditation movement.

Yoga angle comparisons are available only when a suitable reference has been configured for a posture. These comparisons describe measured joints and are not an overall score of the user’s form.

## Requirements

- Python 3.12
- A modern web browser
- A webcam for live tracking

## Run locally

Clone the repository and install its dependencies:

```powershell
git clone https://github.com/SauravDeka/FitFlow-Motion-v1.git
cd FitFlow-Motion-v1
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt

```powershell
git clone https://github.com/SauravDeka/FitFlow-Motion-v1.git
cd FitFlow-Motion-v1
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
