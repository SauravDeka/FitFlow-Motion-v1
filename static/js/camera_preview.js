(() => {
  const video = document.getElementById("camera-preview");
  const overlay = document.getElementById("pose-overlay");
  const startButton = document.getElementById("camera-start");
  const stopButton = document.getElementById("camera-stop");
  const message = document.getElementById("camera-message");
  const status = document.getElementById("camera-status");
  const trackingMessage = document.getElementById("tracking-message");
  const saveStatus = document.getElementById("workout-save-status");
  const meditationMusic = document.getElementById("meditation-music");
  const voice = window.fitflowVoice;
  const mode = document.body.dataset.trackingMode;
  const serverVoiceEnabled = document.body.dataset.groqVoiceEnabled === "true" || mode === "meditation";
  const announceFallback = (...args) => {
    if (!serverVoiceEnabled) voice?.announce(...args);
  };
  if (!video || !overlay || !startButton || !stopButton || !message || !status || !trackingMessage) return;

  const context = overlay.getContext("2d");
  const capture = document.createElement("canvas");
  const captureContext = capture.getContext("2d", { willReadFrequently: false });
  const connections = [[11,12],[11,13],[13,15],[12,14],[14,16],[11,23],[12,24],[23,24],[23,25],[24,26],[25,27],[26,28],[27,29],[28,30],[29,31],[30,32],[27,31],[28,32]];
  let stream = null;
  let socket = null;
  let framePending = false;
  let lastFrameAt = 0;
  let timerStartedAt = null;
  let meditationPersonVisible = true;
  let postureReadySince = null;
  let timerHandle = null;
  let meditationSaved = false;
  let meditationReport = null;

  const reportCheckDefinitions = [
    ["seated", "Seated position"],
    ["upright", "Upright torso"],
    ["head_aligned", "Head centered"],
    ["shoulders_level", "Shoulders level"],
    ["body_stable", "Body stability"],
  ];

  const createMeditationReport = (startedAt) => ({
    startedAt,
    movementEvents: 0,
    last: null,
    currentStatus: null,
    currentStatusSince: 0,
    currentIssueSeconds: {},
    timeline: [],
    totals: { good: 0, adjustment: 0, not_assessable: 0 },
    checks: Object.fromEntries(reportCheckDefinitions.map(([key, label]) => [key, { key, label, good: 0, adjustment: 0 }])),
  });

  const addMeditationSegment = (statusName, flags, seconds) => {
    if (!meditationReport || seconds <= 0) return;
    meditationReport.totals[statusName] += seconds;
    if (statusName === "good" || statusName === "adjustment") {
      reportCheckDefinitions.forEach(([key]) => {
        const check = meditationReport.checks[key];
        if (flags?.[key] === true) check.good += seconds;
        else if (flags?.[key] === false) check.adjustment += seconds;
      });
    }
  };

  const closeMeditationStatusInterval = (endSeconds) => {
    if (!meditationReport?.currentStatus) return;
    const startSeconds = meditationReport.currentStatusSince;
    if (endSeconds - startSeconds >= 1.5 && ["adjustment", "not_assessable"].includes(meditationReport.currentStatus)) {
      const reasonKeys = Object.entries(meditationReport.currentIssueSeconds)
        .filter(([, seconds]) => seconds >= 0.25)
        .sort((a, b) => b[1] - a[1])
        .slice(0, 3)
        .map(([key]) => key);
      meditationReport.timeline.push({ status: meditationReport.currentStatus, start_seconds: Number(startSeconds.toFixed(1)), end_seconds: Number(endSeconds.toFixed(1)), reason_keys: reasonKeys });
    }
  };

  const addMeditationIssueTime = (flags, seconds) => {
    if (!meditationReport || seconds <= 0) return;
    reportCheckDefinitions.forEach(([key]) => {
      if (flags?.[key] === false) meditationReport.currentIssueSeconds[key] = (meditationReport.currentIssueSeconds[key] || 0) + seconds;
    });
  };

  const postureObservation = (result) => {
    const posture = result?.posture;
    if (result?.error || !posture?.landmarks_visible || !posture?.pose_detected || !posture?.baseline_ready) {
      return { status: "not_assessable", flags: null };
    }
    const flags = Object.fromEntries(reportCheckDefinitions.map(([key]) => [key, typeof posture[key] === "boolean" ? posture[key] : null]));
    return { status: posture.posture_good ? "good" : "adjustment", flags };
  };

  const recordMeditationFrame = (result) => {
    if (mode !== "meditation" || timerStartedAt === null || !meditationReport || meditationSaved) return;
    const elapsed = Math.max(0, Math.min(Number(document.body.dataset.sessionDuration) * 60, (Date.now() - timerStartedAt) / 1000));
    const observation = postureObservation(result);
    if (observation.flags?.body_stable === false
        && meditationReport.last?.flags?.body_stable !== false) {
      meditationReport.movementEvents += 1;
    }
    if (meditationReport.last) {
      const previous = meditationReport.last;
      const delta = Math.max(0, elapsed - previous.elapsed);
      const credited = Math.min(delta, 0.6);
      addMeditationSegment(previous.status, previous.flags, credited);
      if (previous.status === "adjustment") addMeditationIssueTime(previous.flags, credited);
      if (delta > credited) {
        const gapStart = previous.elapsed + credited;
        addMeditationSegment("not_assessable", null, delta - credited);
        if (meditationReport.currentStatus !== "not_assessable") {
          closeMeditationStatusInterval(gapStart);
          meditationReport.currentStatus = "not_assessable";
          meditationReport.currentStatusSince = gapStart;
          meditationReport.currentIssueSeconds = {};
        }
      }
    }
    if (meditationReport.currentStatus !== observation.status) {
      closeMeditationStatusInterval(elapsed);
      meditationReport.currentStatus = observation.status;
      meditationReport.currentStatusSince = elapsed;
      meditationReport.currentIssueSeconds = {};
    }
    meditationReport.last = { elapsed, ...observation };
  };

  const finalizedMeditationReport = () => {
    if (!meditationReport) return {};
    const cap = Number(document.body.dataset.sessionDuration) * 60;
    const activeSeconds = Math.max(0, Math.min(cap, (Date.now() - meditationReport.startedAt) / 1000));
    if (meditationReport.last) {
      const last = meditationReport.last;
      const delta = Math.max(0, activeSeconds - last.elapsed);
      const credited = Math.min(delta, 0.6);
      addMeditationSegment(last.status, last.flags, credited);
      if (last.status === "adjustment") addMeditationIssueTime(last.flags, credited);
      if (delta > 0.6) {
        const gapStart = last.elapsed + 0.6;
        addMeditationSegment("not_assessable", null, delta - 0.6);
        if (meditationReport.currentStatus !== "not_assessable") {
          closeMeditationStatusInterval(gapStart);
          meditationReport.currentStatus = "not_assessable";
          meditationReport.currentStatusSince = gapStart;
          meditationReport.currentIssueSeconds = {};
        }
      }
      closeMeditationStatusInterval(activeSeconds);
    } else {
      meditationReport.totals.not_assessable = activeSeconds;
    }
    const totals = meditationReport.totals;
    const assessable = totals.good + totals.adjustment;
    const checks = Object.values(meditationReport.checks).map((check) => {
      const measured = check.good + check.adjustment;
      return {
        key: check.key,
        label: check.label,
        good_seconds: Number(check.good.toFixed(1)),
        adjustment_seconds: Number(check.adjustment.toFixed(1)),
        consistency_percent: measured ? Number((check.good / measured * 100).toFixed(1)) : null,
      };
    });
    return {
      movement_events: meditationReport.movementEvents,
      active_seconds: Number(activeSeconds.toFixed(1)),
      assessable_seconds: Number(assessable.toFixed(1)),
      good_seconds: Number(totals.good.toFixed(1)),
      adjustment_seconds: Number(totals.adjustment.toFixed(1)),
      not_assessable_seconds: Number(totals.not_assessable.toFixed(1)),
      tracking_coverage_percent: activeSeconds ? Number((assessable / activeSeconds * 100).toFixed(1)) : 0,
      posture_consistency_percent: assessable ? Number((totals.good / assessable * 100).toFixed(1)) : null,
      checks,
      timeline: meditationReport.timeline.slice(-80),
    };
  };

  const saveCompletedMeditation = async (report) => {
    if (meditationSaved) return;
    meditationSaved = true;
    try {
      const response = await fetch("/meditation/complete", {
        method: "POST",
        headers: { "X-Requested-With": "XMLHttpRequest", "Content-Type": "application/json" },
        credentials: "same-origin",
        body: JSON.stringify({ report }),
      });
      if (!response.ok) throw new Error("Could not save meditation history.");
      const result = await response.json();
      if (!result.saved) throw new Error(result.error || "Could not save meditation history.");
      const caption = document.getElementById("timer-caption");
      if (caption) caption.textContent = "Meditation complete Â· saved to your history.";
      const reportLink = document.getElementById("meditation-report-link");
      if (reportLink && result.report_url) {
        reportLink.href = result.report_url;
        reportLink.hidden = false;
      }
    } catch (error) {
      meditationSaved = false;
      const caption = document.getElementById("timer-caption");
      if (caption) caption.textContent = "Meditation complete, but history could not be saved. Return to the dashboard and try again.";
      console.error("Meditation history save failed:", error);
    }
  };

  const drawPose = (landmarks) => {
    context.clearRect(0, 0, overlay.width, overlay.height);
    if (!landmarks?.length) return;
    context.lineWidth = Math.max(3, overlay.width / 180);
    context.strokeStyle = "#31d158";
    for (const [a, b] of connections) {
      if ((landmarks[a]?.visibility ?? 0) < 0.55 || (landmarks[b]?.visibility ?? 0) < 0.55) continue;
      context.beginPath();
      context.moveTo(landmarks[a].x * overlay.width, landmarks[a].y * overlay.height);
      context.lineTo(landmarks[b].x * overlay.width, landmarks[b].y * overlay.height);
      context.stroke();
    }
    context.fillStyle = "#2563eb";
    for (const point of landmarks) {
      if ((point.visibility ?? 0) < 0.55) continue;
      context.beginPath();
      context.arc(point.x * overlay.width, point.y * overlay.height, Math.max(4, overlay.width / 110), 0, Math.PI * 2);
      context.fill();
    }
  };

  const updateMeditationTimer = () => {
    if (mode !== "meditation" || timerStartedAt === null) return;
    const totalMs = Number(document.body.dataset.sessionDuration) * 60_000;
    const elapsedMs = Date.now() - timerStartedAt;
    const remainingMs = Math.max(0, totalMs - elapsedMs);
    const seconds = Math.ceil(remainingMs / 1000);
    const timer = document.getElementById("meditation-timer");
    const progress = document.getElementById("meditation-progress");
    const caption = document.getElementById("timer-caption");
    if (timer) timer.textContent = `${String(Math.floor(seconds / 60)).padStart(2, "0")}:${String(seconds % 60).padStart(2, "0")}`;
    if (progress) progress.style.width = `${Math.min(100, (elapsedMs / totalMs) * 100)}%`;
    if (caption) caption.textContent = "Posture is tracked quietly throughout your session.";
    if (remainingMs <= 0) {
      window.clearInterval(timerHandle);
      timerHandle = null;
      if (caption) caption.textContent = "Meditation complete.";
      if (meditationMusic) {
        meditationMusic.pause();
        meditationMusic.currentTime = 0;
      }
      trackingMessage.textContent = "Your meditation time is complete. Take a moment before you finish.";
      status.textContent = "Meditation complete";
      socket?.emit("coach_event", { event: "meditation_completed" });
      announceFallback("Your meditation is complete. Take a moment before you continue.", { priority: true, calm: true });
      saveCompletedMeditation(finalizedMeditationReport());
    }
  };

  const handleTracking = (result) => {
    if (!result) return;
    if (mode === "meditation") meditationPersonVisible = result.pose_detected !== false;
    recordMeditationFrame(result);
    if (mode === "meditation") {
      document.querySelectorAll("#meditation-readiness-list [data-check]").forEach((item) => {
        const value = result.posture?.[item.dataset.check];
        item.dataset.state = value === true ? "good" : value === false ? "adjust" : "unavailable";
        const mark = item.querySelector("i");
        if (mark) mark.textContent = value === true ? "✓" : value === false ? "•" : "–";
      });
      const stability = document.getElementById("meditation-stability-status");
      if (stability) stability.textContent = !result.posture?.landmarks_visible
        ? "Stability unavailable · keep your face, hips and knees visible."
        : !result.posture.baseline_ready ? "Learning your seated baseline…"
        : result.posture.body_stable ? "Body steady" : "Body movement detected";
    }
    if (result.error) {
      if (mode === "meditation" && timerStartedAt === null) postureReadySince = null;
      status.textContent = result.error;
      if (mode !== "meditation") trackingMessage.textContent = result.error;
      return;
    }
    drawPose(result.landmarks);
    if (mode === "meditation") {
      trackingMessage.textContent = timerStartedAt === null
        ? (result.posture?.message || "Hold a comfortable seated position to start.")
        : "Your posture is being tracked quietly throughout your session.";
    } else {
      trackingMessage.textContent = result.message || (result.pose_detected ? "Pose detected." : "Move into view.");
    }

    if (mode === "workout") {
      const reps = document.getElementById("live-reps");
      const sets = document.getElementById("live-sets");
      if (reps && result.reps !== undefined) reps.textContent = result.reps;
      if (sets && result.sets_done !== undefined) sets.textContent = `${result.sets_done} / ${result.target_sets}`;
      const progressFill = document.getElementById("set-progress-fill");
      if (progressFill && result.sets_done !== undefined) {
        progressFill.style.width = `${Math.min(100, (result.sets_done / Math.max(1, result.target_sets)) * 100)}%`;
      }
      status.textContent = result.pose_detected ? "Pose tracking is live" : "Looking for your poseâ€¦";
      if (result.set_saved && saveStatus) {
        saveStatus.textContent = `Set ${result.sets_saved_through} saved to your workout history.`;
        announceFallback(`Great work. Set ${result.sets_saved_through} is complete. Take a short breath, then continue.`, { priority: true });
      } else if (result.history_save_error && saveStatus) {
        saveStatus.textContent = "A completed set could not be saved yet. It will retry automatically; check the Flask terminal if this continues.";
      }
      if (result.pose_detected && result.message) {
        announceFallback(result.message, { key: `workout:${result.message}`, requiredSamples: 3, cooldownMs: 15_000 });
      } else if (!result.pose_detected && result.message) {
        announceFallback(result.message, { key: `workout:${result.message}`, requiredSamples: 5, cooldownMs: 20_000 });
      }
    } else if (mode === "meditation") {
      const postureReady = Boolean(result.posture?.posture_good);
      if (timerStartedAt === null && postureReady) {
        const now = Date.now();
        postureReadySince ??= now;
        const secondsLeft = Math.max(0, Math.ceil((5000 - (now - postureReadySince)) / 1000));
        if (secondsLeft > 0) {
          status.textContent = "Posture steady Â· preparing";
          trackingMessage.textContent = "Hold a comfortable seated position; the timer begins when ready.";
          const caption = document.getElementById("timer-caption");
          if (caption) caption.textContent = "Hold your seated posture steadily for 5 seconds to begin.";
        } else {
          voice?.cancel();
          timerStartedAt = now;
          meditationReport = createMeditationReport(now);
          status.textContent = "Meditation started";
          trackingMessage.textContent = "Your posture is being tracked quietly throughout your session.";
          recordMeditationFrame(result);
          socket?.emit("coach_event", { event: "meditation_ready" });
          announceFallback("Your seated posture is steady. Begin with a slow, easy breath.", { priority: true, calm: true });
          if (meditationMusic) {
            meditationMusic.volume = 0.35;
            meditationMusic.currentTime = 0;
            meditationMusic.play().catch((error) => {
              console.warn("Meditation music could not start:", error);
              const caption = document.getElementById("timer-caption");
              if (caption) caption.textContent = "Allow audio playback in your browser to hear the selected music.";
            });
          }
          timerHandle = window.setInterval(updateMeditationTimer, 250);
        }
      } else if (timerStartedAt === null && !postureReady) {
        postureReadySince = null;
        status.textContent = "Checking seated postureâ€¦";
        if (result.message) {
          const caption = document.getElementById("timer-caption");
          if (caption) caption.textContent = result.posture?.message || "Hold a comfortable seated position to begin.";
          announceFallback(result.message, { key: `meditation:${result.message}`, requiredSamples: 3, cooldownMs: 30_000, calm: true });
        }
      }
    } else if (mode === "yoga") {
      const yoga = result.yoga || {};
      const step = document.getElementById("yoga-step");
      const name = document.getElementById("yoga-posture-name");
      const cue = document.getElementById("yoga-cue");
      const rounds = document.getElementById("yoga-rounds");
      const progressLabel = document.getElementById("yoga-progress-label");
      const progress = document.getElementById("yoga-progress");
      const hold = document.getElementById("yoga-hold");
      const postureImage = document.getElementById("yoga-posture-image");
      const saveStatus = document.getElementById("yoga-save-status");
      const reportLink = document.getElementById("yoga-report-link");
      const sequenceCompleted = Boolean(yoga.sequence_completed || yoga.round_completed);
      if (step) step.textContent = sequenceCompleted ? "SEQUENCE COMPLETE Â· 12 OF 12" : `NEXT Â· STEP ${yoga.step || 1} OF 12`;
      if (name) name.textContent = sequenceCompleted ? "Surya Namaskar complete" : (yoga.step_label || yoga.step_name || "Pranamasana");
      if (cue) cue.textContent = sequenceCompleted ? "You completed all 12 postures. Take a comfortable breath." : (yoga.cue || "Move into the first posture when you are ready.");
      if (rounds && yoga.rounds_completed !== undefined) rounds.textContent = yoga.rounds_completed;
      const completed = sequenceCompleted ? 12 : Math.max(0, (yoga.step || 1) - 1);
      if (progressLabel) progressLabel.textContent = `${completed} / 12`;
      if (progress) progress.style.width = `${(completed / 12) * 100}%`;
      if (hold) hold.textContent = `${Number(yoga.stable_seconds || 0).toFixed(1)} / ${Number(yoga.hold_seconds || 0.75).toFixed(1)} sec`;
      if (postureImage) {
        const imageStep = sequenceCompleted ? 12 : Math.min(12, Math.max(1, Math.trunc(Number(yoga.step) || 1)));
        if (postureImage.dataset.step !== String(imageStep)) {
          postureImage.src = postureImage.dataset.srcTemplate.replace("__STEP__", imageStep);
          postureImage.dataset.step = String(imageStep);
        }
        postureImage.alt = `Step ${imageStep} posture reference`;
      }
      const metrics = yoga.metrics || {};
      const elbows = document.getElementById("yoga-elbows");
      const elbowLabel = document.getElementById("yoga-elbows-label");
      const hips = document.getElementById("yoga-hips");
      const hipLabel = document.getElementById("yoga-hips-label");
      const knees = document.getElementById("yoga-knees");
      const kneeLabel = document.getElementById("yoga-knees-label");
      const viewSide = document.getElementById("yoga-view-side");
      const showAngle = (...values) => {
        const visibleValues = values.filter(Number.isFinite);
        return visibleValues.length
          ? `${Math.round(visibleValues.reduce((total, value) => total + value, 0) / visibleValues.length)}Â°`
          : "â€”";
      };
      if (viewSide) viewSide.textContent = yoga.both_sides_visible
        ? "Using both visible sides"
        : yoga.active_side
          ? `Using clearer ${yoga.active_side} side`
          : "Waiting for visible landmarks";
      const currentStep = Number(yoga.step || 1);
      const foldPosture = [3, 10].includes(currentStep);
      const invertedVPosture = currentStep === 8;
      const stepFive = currentStep === 5;
      const stepFiveMountain = stepFive && metrics.step5_variant === "mountain";
      if (elbowLabel) elbowLabel.textContent = foldPosture ? "Torso lean" : "Elbows";
      if (hipLabel) hipLabel.textContent = stepFive
        ? (stepFiveMountain ? "Inverted V angle" : "Plank body line")
        : invertedVPosture ? "Shoulderâ€“hipâ€“ankle V" : "Hips";
      if (kneeLabel) kneeLabel.textContent = stepFive
        ? (stepFiveMountain ? "Hip rise" : "Hip offset")
        : invertedVPosture ? "Hip rise" : "Knees";
      const showSideAngle = (joint) => {
        const left = metrics[`left_${joint}`];
        const right = metrics[`right_${joint}`];
        if (yoga.both_sides_visible && Number.isFinite(left) && Number.isFinite(right) && Math.abs(left - right) <= 35) {
          return showAngle(left, right);
        }
        const selected = yoga.active_side ? metrics[`${yoga.active_side}_${joint}`] : null;
        return Number.isFinite(selected) ? showAngle(selected) : showAngle(left, right);
      };
      if (elbows) elbows.textContent = foldPosture
        ? (Number.isFinite(metrics.signed_torso_lean)
          ? `${Math.abs(Math.round(metrics.signed_torso_lean))}Â° ${metrics.signed_torso_lean >= 0 ? "forward" : "back"}`
          : "â€”")
        : showSideAngle("elbow");
      if (hips) hips.textContent = stepFiveMountain
        ? showAngle(yoga.active_side ? metrics[`${yoga.active_side}_v_angle`] : null)
        : stepFive || invertedVPosture
          ? showAngle(metrics.shoulder_hip_ankle)
        : showSideAngle("hip");
      const activeHipOffset = yoga.active_side
        ? metrics[`${yoga.active_side}_hip_shoulder_ratio`]
        : metrics.hip_shoulder_ratio;
      if (knees) knees.textContent = Number.isFinite(activeHipOffset) && (stepFive || invertedVPosture)
        ? stepFiveMountain
          ? `${Math.max(0, Math.round(-activeHipOffset * 100))}%`
          : stepFive
            ? `${activeHipOffset > 0 ? "+" : ""}${Math.round(activeHipOffset * 100)}%`
            : `${Math.max(0, Math.round(-activeHipOffset * 100))}%`
        : showSideAngle("knee");
      const assessment = yoga.assessment || {};
      const assessmentStatus = document.getElementById("yoga-assessment-status");
      const assessmentChecks = document.getElementById("yoga-assessment-checks");
      const trackingLabels = {
        clear: "Tracking clear Â· pose checks available",
        limited: "Tracking limited Â· some checks are not visible",
        unassessable: "Canâ€™t assess yet Â· adjust your camera view",
        transition: "Move into the next posture",
        complete: "Sequence complete",
      };
      if (assessmentStatus) {
        const availableChecks = Number(assessment.assessable_checks || 0);
        const totalChecks = Number(assessment.total_checks || 0);
        const coverage = totalChecks ? ` Â· ${availableChecks}/${totalChecks} checks visible` : "";
        const poseLabel = assessment.pose_status === "not_matched"
          ? "Pose needs adjustment"
          : assessment.pose_status === "candidate"
            ? "Pose shape found Â· settling"
            : assessment.pose_status === "holding_candidate"
              ? "Pose within accepted range Â· holding"
              : assessment.pose_status === "waiting_for_transition"
                ? "Move into the next posture"
                : "";
        assessmentStatus.textContent = `${trackingLabels[assessment.tracking_status] || "Checking posture and landmark visibilityâ€¦"}${coverage}${poseLabel ? ` Â· ${poseLabel}` : ""}`;
        assessmentStatus.dataset.state = assessment.tracking_status || "pending";
      }
      if (assessmentChecks) {
        assessmentChecks.replaceChildren();
        (assessment.checks || []).forEach((check) => {
          const item = document.createElement("li");
          item.className = `assessment-${check.status || "unavailable"}`;
          const mark = document.createElement("span");
          mark.setAttribute("aria-hidden", "true");
          mark.textContent = check.status === "met" ? "âœ“" : check.status === "adjust" ? "â€¢" : "â€“";
          const label = document.createElement("span");
          label.textContent = check.label || "Posture check";
          item.append(mark, label);
          assessmentChecks.append(item);
        });
      }
      status.textContent = sequenceCompleted ? "All 12 postures complete" : !result.pose_detected ? "Looking for your full-body poseâ€¦" : yoga.awaiting_transition ? "Move into the next posture to start its hold" : yoga.pose_matched ? "Posture recognized Â· stay within range" : "Checking the current postureâ€¦";
      if (yoga.round_completed) {
        trackingMessage.textContent = yoga.round_saved
          ? "Full round complete and saved to Yoga History. Take a comfortable breath before continuing."
          : yoga.history_save_error
            ? "Round complete, but it could not be saved. Check your connection before leaving."
            : "Full round complete. Take a comfortable breath before continuing.";
        if (saveStatus) saveStatus.textContent = yoga.round_saved ? "Your completed round is saved to Yoga History." : "Saving the completed roundâ€¦";
        if (reportLink && yoga.round_saved && yoga.report_id) {
          reportLink.href = `${reportLink.dataset.reportBase}${encodeURIComponent(yoga.report_id)}`;
          reportLink.hidden = false;
        }
        if (yoga.round_saved) announceFallback("Excellent work. You completed one full Surya Namaskar round. Take a comfortable breath.", { priority: true, calm: true });
      } else if (sequenceCompleted) {
        trackingMessage.textContent = "Your Surya Namaskar sequence is complete. Take a comfortable breath before ending the session.";
        if (saveStatus && yoga.round_saved) saveStatus.textContent = "Your completed round is saved to Yoga History.";
      } else if (yoga.step_advanced) {
        trackingMessage.textContent = `Posture ${yoga.completed_step} recognized. ${yoga.cue || "Move smoothly into the next posture."}`;
        announceFallback(yoga.cue || "Good. Move smoothly into the next posture.", { priority: true, calm: true });
      } else {
        trackingMessage.textContent = result.message || "Move into the posture shown on the left.";
        if (result.message && !yoga.pose_matched) announceFallback(result.message, { key: `yoga:${yoga.step}:${result.message}`, requiredSamples: 4, cooldownMs: 20_000, calm: true });
      }
    }
  };

  const sendFrames = () => {
    if (!stream || !socket?.connected) return;
    const now = performance.now();
    if (!framePending && now - lastFrameAt >= 120 && video.readyState >= HTMLMediaElement.HAVE_CURRENT_DATA) {
      lastFrameAt = now;
      const width = Math.min(480, video.videoWidth);
      const height = Math.max(1, Math.round(video.videoHeight * width / video.videoWidth));
      capture.width = width;
      capture.height = height;
      captureContext.drawImage(video, 0, 0, width, height);
      framePending = true;
      socket.emit("video_frame", { frame: capture.toDataURL("image/jpeg", 0.62) }, (result) => {
        framePending = false;
        handleTracking(result);
      });
    }
    if (stream) window.requestAnimationFrame(sendFrames);
  };

  const stopCamera = () => {
    voice?.cancel();
    if (meditationMusic) {
      meditationMusic.pause();
      meditationMusic.currentTime = 0;
    }
    if (stream) stream.getTracks().forEach((track) => track.stop());
    stream = null;
    socket?.disconnect();
    socket = null;
    framePending = false;
    context.clearRect(0, 0, overlay.width, overlay.height);
    video.srcObject = null;
    message.hidden = false;
    startButton.disabled = false;
    stopButton.disabled = true;
    status.textContent = "Camera is off";
  };

  startButton.addEventListener("click", async () => {
    startButton.disabled = true;

    if (!serverVoiceEnabled && !voice?.available) {
      status.textContent = "Voice output is not supported by this browser.";
    } else if (!serverVoiceEnabled) {
      voice.announce(mode === "meditation" ? "Starting your meditation session." : mode === "yoga" ? "Starting your Surya Namaskar session. Follow each posture at a comfortable pace." : "Starting your workout session.", { priority: true, calm: mode !== "workout" });
    }
    status.textContent = "Requesting camera accessâ€¦";
    try {
      if (!navigator.mediaDevices?.getUserMedia) throw new Error("Camera access is unavailable in this browser.");
      stream = await navigator.mediaDevices.getUserMedia({
        video: { width: { ideal: 640 }, height: { ideal: 480 }, facingMode: "user" },
        audio: false,
      });
      video.srcObject = stream;
      await video.play();
      overlay.width = video.videoWidth;
      overlay.height = video.videoHeight;
      message.hidden = true;
      stopButton.disabled = false;
      status.textContent = "Connecting to pose trackingâ€¦";
      if (typeof window.io !== "function") throw new Error("The live connection library did not load. Check your internet connection and refresh.");
      socket = window.io({ transports: ["websocket", "polling"] });
      socket.on("connect", () => {
        status.textContent = "Pose tracker connected";
        if (mode === "workout") socket.emit("coach_event", { event: "workout_started" });
        if (mode === "yoga") socket.emit("coach_event", { event: "yoga_started" });
        window.requestAnimationFrame(sendFrames);
      });
      socket.on("coach_voice", (payload) => {
        if (mode === "meditation" && timerStartedAt !== null) {
          if (!["meditation_ready", "meditation_completed", "meditation_out_of_frame"].includes(payload?.event)) return;
          if (payload.event === "meditation_out_of_frame" && meditationPersonVisible) return;
        }
        if (payload?.text) {
          if (serverVoiceEnabled && voice?.playServerAudio) voice.playServerAudio(payload.audio, payload.text, payload.content_type);
          else voice?.announce(payload.text, { priority: true, calm: mode === "meditation" });
        }
      });
      socket.on("connect_error", (error) => {
        status.textContent = "Could not connect to pose tracking. Restart the app and try again.";
        console.error("Pose tracking connection error:", error);
      });
      socket.on("disconnect", () => {
        framePending = false;
        if (stream) status.textContent = "Pose tracking disconnected";
      });
    } catch (error) {
      if (meditationMusic) meditationMusic.pause();
      if (stream) stream.getTracks().forEach((track) => track.stop());
      stream = null;
      video.srcObject = null;
      message.hidden = false;
      stopButton.disabled = true;
      startButton.disabled = false;
      status.textContent = error.name === "NotAllowedError"
        ? "Camera permission denied. Allow camera access in browser site settings and try again."
        : error.message || "Could not start camera. Check it is connected and not in use by another app.";
      console.error("Camera/tracking error:", error);
    }
  });

  stopButton.addEventListener("click", stopCamera);
  window.addEventListener("pagehide", () => {
    if (meditationMusic) meditationMusic.pause();
    if (stream) stream.getTracks().forEach((track) => track.stop());
    socket?.disconnect();
  });
})();


