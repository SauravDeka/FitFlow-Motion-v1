"""Guided, landmark-based Surya Namaskar sequence tracking.

Uses the clearer left or right landmark chain, similar to the existing exercise
detectors. World landmarks supply joint angles when available; image points
supply screen-relative checks. Floor and hand contact are not inferred.
"""
from collections import deque
import math
import time
from statistics import median

MIN_VISIBILITY = 0.45
POSE_HOLD_SECONDS = 3.0
MAX_GAP_SECONDS = 0.35
HOLD_SETTLE_SECONDS = 0.35
SETTLE_MEAN_SHIFT = 0.018
SETTLE_MAX_SHIFT = 0.035
# Preserve the existing pixel thresholds at a typical full-body framing while
# expressing motion in torso-length units for different camera distances.
REFERENCE_TORSO_SCALE = 0.20

# Initial, application-specific included-angle bands (degrees), indexed by the
# Surya Namaskar step number. These preserve current pass boundaries while
# making both ends explicit; they are not clinical or universal yoga standards.
# Spatial, visibility, transition, and hold checks remain
# separate requirements, so passing an angle band alone cannot advance a step.
ANGLE_RANGES = {
    1:  {"torso": (0, 28), "knee": (145, 180)},
    # Body-relative hip-shoulder-elbow included angle, not anatomical shoulder
    # flexion from Mullerpatan et al. (2019), doi:10.4103/ijoy.IJOY_26_18.
    # This provisional detection band is project-defined, not a paper-derived
    # scoring reference. It stays meaningful when the torso bends backward.
    2:  {"elbow": (135, 180), "knee": (145, 180), "arm_elevation": (140, 180)},
    3:  {"fold_hip": (0, 150), "deep_fold_hip": (0, 80), "torso_lean": (35, 90), "knee": (135, 180)},
    4:  {"front_knee": (0, 125), "back_knee": (135, 180)},
    5:  {"elbow": (140, 180), "plank_line": (145, 180), "plank_knee": (135, 180)},
    6:  {"elbow": (35, 130), "knee": (0, 180), "torso": (50, 180)},
    7:  {"hip": (0, 170), "elbow": (65, 180)},
    8:  {"elbow": (115, 180), "inverted_v": (0, 155)},
    9:  {"front_knee": (0, 140), "back_knee": (135, 180)},
    10: {"fold_hip": (0, 150), "deep_fold_hip": (0, 80), "torso_lean": (35, 90), "knee": (135, 180)},
    11: {"elbow": (115, 180), "knee": (125, 180)},
    12: {"torso": (0, 28), "knee": (145, 180)},
}


def _within_angle(value, band):
    """Return whether an available angle is inside an inclusive pose band."""
    return value is not None and band[0] <= value <= band[1]

# MediaPipe Pose IDs: shoulder, elbow, wrist, hip, knee, ankle.
SIDE_JOINTS = {
    "left": (11, 13, 15, 23, 25, 27),
    "right": (12, 14, 16, 24, 26, 28),
}
LEFT_WRIST, RIGHT_WRIST = 15, 16

# Published elbow-flexion means, degrees, Table 1 (poses 1-12).
# Mullerpatan et al. 2019, doi:10.4103/ijoy.IJOY_26_18.
# Observational data from ten practitioners, NOT pose acceptance thresholds.
# Pose 5 in this study is mountain; never apply that value to plank.
RESEARCH_ELBOW_MEANS = (112.5, 32.5, 23.4, 30.3, 27.1, 116.3,
                        27.3, 22.3, 26.2, 24.2, 36.8, 113.2)
RESEARCH_URL = "https://pmc.ncbi.nlm.nih.gov/articles/PMC6521759/"
# Table 1 knee-flexion means checked on 2026-11-19. These nonnegative
# observations can support an exploratory flexion-proxy comparison only.
# Do not copy a repeated pose's value into a different step.
RESEARCH_KNEE_MEANS = {2: 5.8, 6: 29.9, 7: 19.5, 8: 2.5, 10: 4.8, 11: 1.6}
RESEARCH_KNEE_UNAVAILABLE = {
    1: "The study mean is signed hyperextension (-3.9 degrees); our unsigned landmark angle cannot distinguish hyperextension from flexion.",
    3: "Table 1 gives a knee mean of 8.3 degrees outside its printed range (-1.7 to 1.3). The reference needs clarification.",
    4: "Front/rear knee reference assignment needs clarification: Table 1 has two unlabeled values and the narrative gives a different lunge peak. No leg reference is guessed.",
    5: "The mountain knee entry needs clarification: its mean/spread and printed range appear inconsistent. The step-8 value is not substituted.",
    9: "Table 1 gives two knee values without explicit front/rear labels. Leg-specific references need confirmation.",
    12: "The study mean is signed hyperextension (-2.7 degrees); our unsigned landmark angle cannot distinguish hyperextension from flexion.",
}

STEPS = [
    {"number": 1, "name": "Pranamasana", "label": "Prayer pose", "cue": "Stand tall with palms together at your chest."},
    {"number": 2, "name": "Hasta Uttanasana", "label": "Raised arms pose", "cue": "Raise your arms overhead and gently lengthen upward."},
    {"number": 3, "name": "Padahastasana", "label": "Standing forward fold", "cue": "Fold from your hips and reach toward your feet."},
    {"number": 4, "name": "Ashwa Sanchalanasana", "label": "Equestrian pose · first side", "cue": "Step one leg back into a steady low lunge."},
    {"number": 5, "name": "Phalakasana", "label": "Plank or inverted-V pose", "cue": "Step into a steady plank, or press back into an inverted V with your hips raised."},
    {"number": 6, "name": "Ashtanga Namaskara", "label": "Eight-point salutation", "cue": "Lower with control; knees, chest, and chin approach the mat."},
    {"number": 7, "name": "Bhujangasana", "label": "Cobra pose", "cue": "Glide forward and gently lift your chest."},
    {"number": 8, "name": "Parvatasana", "label": "Mountain pose", "cue": "Press back into the inverted V again."},
    {"number": 9, "name": "Ashwa Sanchalanasana", "label": "Equestrian pose · return lunge", "cue": "Step one foot forward beside your hands and hold the lunge."},
    {"number": 10, "name": "Padahastasana", "label": "Standing forward fold", "cue": "Bring your feet together and fold toward your legs."},
    {"number": 11, "name": "Hasta Uttanasana", "label": "Raised arms pose", "cue": "Rise smoothly and reach both arms overhead."},
    {"number": 12, "name": "Pranamasana", "label": "Prayer pose", "cue": "Return to standing with palms together at your chest."},
]


class SuryaNamaskarTracker:
    """Advance after each accepted pose is maintained for the hold duration."""

    def __init__(self):
        self.step_index = 0
        self.rounds_completed = 0
        self.sequence_completed = False
        self._pose_since = None
        self._last_pose_at = None

        self._stability_history = deque(maxlen=8)
        self._candidate_side = None
        self._transition_reference = None
        self._facing_direction = None
        self._round_started_at = time.monotonic()
        self._posture_reports = []
        # Retain only accepted-pose frames for a temporal report rather than
        # grading a posture from a single noisy completion frame.
        self._hold_check_history = deque(maxlen=60)
        self._angle_evidence = deque()

    def update(self, landmarks, world_landmarks=None, image_size=None, timestamp=None):
        now = time.monotonic() if timestamp is None else timestamp
        # This session is one 12-posture round. Keep its final state stable and
        # never re-enter posture 1 or emit another round-completed event.
        if self.sequence_completed:
            return self._status("All 12 postures are complete. This round has ended.")
        if not landmarks or len(landmarks) <= 28:
            self._reset_hold()
            return self._status("Move back until your full body is visible.", pose_detected=False)

        image = [self._xyz(point) for point in landmarks]
        width, height = image_size or (1, 1)
        image_aspect = float(width) / max(float(height), 1.0)
        if world_landmarks and len(world_landmarks) > 28:
            measurement = [self._xyz(point) for point in world_landmarks]
        else:
            measurement = [(x * image_aspect, y, z) for x, y, z in image]

        metrics = self._measure(landmarks, image, measurement, image_aspect)
        metrics["measurement_source"] = (
            "world_landmarks" if world_landmarks and len(world_landmarks) > 28
            else "image_xy_relative_z"
        )
        if metrics["active_side"] is None:
            self._reset_hold()
            result = self._status("Move so one clear side of your body, from shoulder to ankle, is visible.")
            result["metrics"] = metrics
            result["assessment"] = self._build_assessment(
                self.step_index, metrics, candidate_match=False, stable=False
            )
            return result

        # Require visible movement away from a completed pose before matching the next.
        if self._transition_reference is not None:
            reference_side, completed_index, reference = self._transition_reference
            moved_away = False
            if metrics.get(f"{reference_side}_quality", 0.0) >= MIN_VISIBILITY:
                current = self._pose_signature(image, reference_side, completed_index)
                shifts = [
                    math.hypot(current[i] - reference[i], current[i + 1] - reference[i + 1])
                    for i in range(0, len(reference), 2)
                ]
                moved_away = (
                    sum(shifts) / max(1, len(shifts)) >= 0.045 / REFERENCE_TORSO_SCALE
                    or max(shifts, default=0.0) >= 0.09 / REFERENCE_TORSO_SCALE
                )
            if not moved_away:
                step = STEPS[self.step_index]
                previous = STEPS[completed_index]
                result = self._status(
                    f"Posture {previous['number']} complete. Begin moving into posture {step['number']}."
                )
                result.update({
                    "step": step["number"], "step_name": step["name"],
                    "step_label": step["label"], "cue": step["cue"],
                    "active_side": metrics["active_side"],
                    "both_sides_visible": metrics["both_sides_visible"],
                    "rounds_completed": self.rounds_completed,
                    "pose_matched": False, "awaiting_transition": True, "stable_seconds": 0.0,
                    "hold_seconds": POSE_HOLD_SECONDS,
                    "step_advanced": False, "round_completed": False,
                    "metrics": metrics,
                    "assessment": {
                        "tracking_status": "transition",
                        "pose_status": "waiting_for_transition",
                        "checks": [],
                    },
                })
                return result
            self._transition_reference = None
            self._reset_hold()
        # Count continuous time inside the accepted pose, not motionlessness.
        # Short intervals between received frames are allowed; long gaps reset.
        if self._last_pose_at is not None and now - self._last_pose_at > MAX_GAP_SECONDS:
            self._reset_hold()

        matched, correction, side = self._matches(self.step_index, metrics)
        if not matched:
            self._reset_hold()
            held = 0.0
        else:
            # A change in the clearer visible side does not break a valid pose.
            self._candidate_side = metrics["active_side"]
            if self._pose_since is None:
                self._pose_since = now
            self._last_pose_at = now
            held = max(0.0, now - self._pose_since)

        # Retain the legacy field name for clients and stored report schemas.
        # It now means an accepted pose is being timed, not stationary landmarks.
        stable = matched and self._pose_since is not None
        current_assessment = self._build_assessment(
            self.step_index, metrics,
            candidate_match=matched, stable=stable, front_side=side,
        )
        if stable:
            self._hold_check_history.append(current_assessment.get("checks", []))
            self._record_angle_evidence(now, metrics, side)
        advanced = stable and held >= POSE_HOLD_SECONDS
        completed_step = STEPS[self.step_index]
        round_elapsed = None
        completed_assessment = None
        if advanced:
            completed_index = self.step_index
            completed_side = self._candidate_side or metrics["active_side"]
            completed_signature = self._pose_signature(image, completed_side, completed_index)
            completed_assessment = self._build_assessment(
                completed_index, metrics, candidate_match=True, stable=True, front_side=side
            )
            completed_assessment = self._summarize_hold_assessment(completed_assessment)
            completed_assessment["angle_evidence"] = self._summarize_angle_evidence()
            self._posture_reports.append(
                self._make_posture_report(completed_step, completed_assessment, held)
            )
            self._transition_reference = (completed_side, completed_index, completed_signature)
            self.step_index += 1
            self._reset_hold()
            if self.step_index == len(STEPS):
                self.rounds_completed += 1
                round_elapsed = max(0.0, now - self._round_started_at)
                self.sequence_completed = True
                # Keep the index on the final valid posture. The completed
                # sequence stays at 12/12 and cannot index beyond STEPS[11].
                self.step_index = len(STEPS) - 1
                self._transition_reference = None
                step = STEPS[self.step_index]
            else:
                step = STEPS[self.step_index]
            correction = "Good. Move into the next posture when ready."
            # The response now describes the next posture, so its hold meter
            # must start at zero instead of carrying the previous pose's hold time.
            held = 0.0
            stable = False
            matched = False
        else:
            step = STEPS[self.step_index]

        message = correction if not matched else (
            "Keep within the accepted pose for the countdown." if stable
            else "Keep your required landmarks visible."
        )
        step_label = step["label"]
        step_cue = step["cue"]
        result = self._status(message)
        result.update({
            "step": step["number"],
            "step_name": step["name"],
            "active_side": metrics["active_side"],
            "both_sides_visible": metrics["both_sides_visible"],
            "step_label": step_label,
            "cue": step_cue,
            "rounds_completed": self.rounds_completed,
            "pose_matched": bool(stable),
            "awaiting_transition": bool(advanced),
            "stable_seconds": round(held, 1),
            "hold_seconds": POSE_HOLD_SECONDS,
            "step_advanced": advanced,
            "completed_step": completed_step["number"] if advanced else None,
            "round_completed": advanced and self.sequence_completed,
            "sequence_completed": self.sequence_completed,
            "round_elapsed_seconds": round(round_elapsed, 2) if round_elapsed is not None else None,
            "metrics": metrics,
            "report": self._make_round_report(round_elapsed) if self.sequence_completed else None,
            "assessment": (
                {"tracking_status": "complete", "pose_status": "complete", "checks": []}
                if self.sequence_completed else
                {"tracking_status": "transition", "pose_status": "waiting_for_transition", "checks": []}
                if advanced else
                self._build_assessment(
                    self.step_index, metrics,
                    candidate_match=matched, stable=stable, front_side=side,
                )
            ),
        })
        return result

    @staticmethod
    def _make_posture_report(step, assessment, held_seconds):
        checks = assessment.get("checks", [])
        met = sum(check.get("status") == "met" for check in checks)
        adjust = sum(check.get("status") == "adjust" for check in checks)
        unavailable = sum(check.get("status") == "unavailable" for check in checks)
        assessable = met + adjust
        return {
            "number": step["number"],
            "name": step["name"],
            "label": step["label"],
            "status": "completed",
            "completed": True,
            "hold_seconds": round(max(0.0, float(held_seconds)), 2),
            "stable_evidence_frames": assessment.get("stable_evidence_frames", 0),
            "checks": checks,
            "checks_met": met,
            "checks_to_adjust": adjust,
            "checks_unavailable": unavailable,
            "assessable_checks": assessable,
            "estimate_percent": round(100 * met / assessable) if assessable else None,
            "limitations": assessment.get("limitations", []),
            "angle_evidence": assessment.get("angle_evidence"),
            "reference_comparison": SuryaNamaskarTracker._compare_report_reference(
                step["number"], assessment.get("angle_evidence")
            ),
        }

    @staticmethod
    def _compare_report_reference(step_number, evidence):
        """Exploratory report comparison only; no validated correctness score."""
        result = {
            "version": 3, "status": "unavailable", "rows": [],
            "similarity": {"percent": None, "compared_joints": 0, "expected_joints": 2,
                           "method": "linear_difference_45deg_v1", "scale_degrees": 45.0,
                           "label": "Experimental reference similarity"},
            "practice_tip": STEPS[step_number - 1]["cue"],
            "source_url": RESEARCH_URL,
            "source": "Mullerpatan et al. (2019), Table 1: elbow and knee flexion",
            "note": "Experimental comparison: 180 minus the landmark included angle is only a flexion proxy. The paper uses anatomically calibrated motion capture. Similarity uses a project-defined formula, not a validated correctness percentage.",
            "guidance": [],
        }
        if not evidence or not evidence.get("rows"):
            result["guidance"] = ["Complete a new session with your joints visible to collect comparison data."]
            return result
        variants = evidence.get("variants", [])
        if step_number == 5 and (len(variants) != 1 or variants[0] not in ("plank", "mountain")):
            result["guidance"] = ["Step 5 variant was unclear or changed during measurement. Keep one chosen variant through the measurement window."]
            return result
        plank = step_number == 5 and variants == ["plank"]
        if plank:
            result["similarity"]["expected_joints"] = 3
            result["practice_tip"] = "Maintain the plank variant you selected, with comfortable elbow and knee extension and a long body line."
            result.update({
                "source": "Project-defined plank geometry (not from the study)",
                "source_url": None,
                "note": "A straight landmark chain has an included angle of 180 degrees. This is a geometric reference, not a validated plank target or correctness score. Do not force joints to match it.",
            })
        keys = ("elbow", "knee", "v_angle") if plank else ("elbow", "knee")
        candidates = [row for row in evidence["rows"] if row.get("measurement") in keys]
        for row in candidates:
            reason = None
            if row.get("source") != "world_landmarks":
                reason = "3D world-landmark measurement unavailable"
            elif row.get("median_degrees") is None or row.get("sample_count", 0) < 3 or row.get("span_seconds", 0) < 0.5:
                reason = "Insufficient measurement samples"
            elif row.get("coverage_percent", 0) < 70:
                reason = "Low landmark coverage"
            elif row["max_degrees"] - row["min_degrees"] > 15:
                reason = "Angle varied too much for a representative comparison"
            elif step_number == 5 and row.get("variant") != variants[0]:
                reason = "Variant does not match the recorded pose"
            # Coverage/spread gates above are project data-quality heuristics,
            # not research-derived posture tolerances; they never affect timing.
            reference_reason = None
            if plank:
                target = 180.0
            elif row["measurement"] == "knee":
                target = RESEARCH_KNEE_MEANS.get(step_number)
                reference_reason = RESEARCH_KNEE_UNAVAILABLE.get(step_number)
            else:
                target = RESEARCH_ELBOW_MEANS[step_number - 1]
            value = row.get("median_degrees")
            proxy = (value if plank else 180.0 - value) if value is not None and not reason else None
            result["rows"].append({
                "measurement": row["measurement"], "label": row["label"], "side": row["side"],
                "leg_role": row.get("leg_role") if row["measurement"] == "knee" else None,
                "measured_degrees": round(proxy, 1) if proxy is not None else None,
                "reference_degrees": target,
                "difference_degrees": round(proxy - target, 1) if proxy is not None and target is not None else None,
                "status": "experimental" if proxy is not None and target is not None else "unavailable",
                "reason": reason,
                "reference_reason": reference_reason,
            })
        usable = [row for row in result["rows"] if row["difference_degrees"] is not None]
        result["status"] = "experimental" if usable else "unavailable"
        if any(row["reason"] for row in result["rows"]):
            result["guidance"].append("For a clearer report, keep the relevant joints in view and reduce rapid adjustments near the end of the hold. This does not change the pose timer.")
        if usable:
            if plank:
                result["guidance"].append("Review your shoulder-hip-ankle line and elbow/knee extension in the tutorial. Keep the position comfortable; do not lock or force joints to reach 180 degrees.")
            else:
                result["guidance"].append("Use the tutorial to review your elbow and knee positions. The signed difference describes more (+) or less (-) estimated flexion than the study mean; it is not an instruction to bend further or straighten to that number.")
        if not candidates:
            result["guidance"].append("No compatible angle measurements are available for comparison.")
        if not plank:
            if any(row["measurement"] == "knee" for row in candidates):
                result["guidance"].append("The knee estimate cannot distinguish backward knee extension from forward bending. Avoid locking the knees; review questionable measurements with an instructor rather than forcing a match.")
            for note in dict.fromkeys(row["reference_reason"] for row in result["rows"] if row.get("reference_reason")):
                result["guidance"].append(note)
            result["guidance"].append("Only eligible elbow and knee measurements are compared, not the whole posture. Hip, spinal and shoulder definitions are not directly interchangeable with our landmark angles.")
        # An explicit, unvalidated project similarity index. 45 degrees is the
        # chosen display scale, NOT a safe tolerance or a study-derived limit.
        # Average sides within each joint, then give each measured joint equal
        # weight. Missing references/data are excluded, never scored as zero.
        joint_scores = {}
        for row in usable:
            difference = row["difference_degrees"]
            if math.isfinite(difference):
                row["similarity_percent"] = round(max(0.0, 100.0 * (1.0 - abs(difference) / 45.0)), 1)
                joint_scores.setdefault(row["measurement"], []).append(row["similarity_percent"])
        if joint_scores:
            means = [sum(scores) / len(scores) for scores in joint_scores.values()]
            result["similarity"].update({"percent": round(sum(means) / len(means)),
                                         "compared_joints": len(means),
                                         "joint_names": sorted(joint_scores)})
            largest = max(usable, key=lambda row: abs(row["difference_degrees"]))
            name = {"elbow": "elbow position", "knee": "knee position", "v_angle": "shoulder-hip-ankle alignment"}[largest["measurement"]]
            result["review_focus"] = f"Review your {largest['side']} {name} in the tutorial. It had the largest measured difference among the compared angles. Do not force a joint to match the reference."
        else:
            result["review_focus"] = "No reliable comparison is available. Keep your full body visible and repeat the session if you want a clearer measurement."
        return result

    def _record_angle_evidence(self, now, metrics, front_side):
        """Report-only samples; never feeds back into pose acceptance."""
        angles = {}
        for side in SIDE_JOINTS:
            for key in ("elbow", "knee", "hip", "arm_elevation", "v_angle", "torso"):
                value = metrics.get(f"{side}_{key}")
                if value is not None and math.isfinite(value):
                    angles[f"{side}_{key}"] = float(value)
        self._angle_evidence.append({
            "time": now, "angles": angles,
            "source": metrics.get("measurement_source", "unknown"),
            "variant": metrics.get("step5_variant") if self.step_index == 4 else None,
            "front_side": front_side if self.step_index in (3, 8) else None,
        })
        # Keep the final second of accepted-pose evidence, not just its first
        # frame or whichever frame happens to produce the highest score.
        while self._angle_evidence and now - self._angle_evidence[0]["time"] > 1.000001:
            self._angle_evidence.popleft()

    def _summarize_angle_evidence(self):
        samples = list(self._angle_evidence)
        labels = {
            "elbow": "Elbow (shoulder-elbow-wrist)",
            "knee": "Knee (hip-knee-ankle)",
            "hip": "Torso-thigh (shoulder-hip-knee)",
            "arm_elevation": "Arm elevation (hip-shoulder-elbow)",
            "v_angle": "Body line (shoulder-hip-ankle)",
            "torso": "Torso tilt from vertical",
        }
        groups = {}
        for sample in samples:
            for name, value in sample["angles"].items():
                side, key = name.split("_", 1)
                identity = (side, key, sample["source"], sample["variant"], sample["front_side"])
                groups.setdefault(identity, []).append((sample["time"], value))
        rows = []
        for (side, key, source, variant, front_side), observations in sorted(groups.items(), key=lambda item: str(item[0])):
            values = [value for _, value in observations]
            span = observations[-1][0] - observations[0][0]
            sufficient = len(values) >= 3 and span >= 0.5
            rows.append({
                "measurement": key, "label": labels[key], "side": side, "source": source,
                "variant": variant, "leg_role": ("front" if side == front_side else "rear") if front_side and key in ("knee", "hip", "v_angle") else None,
                "median_degrees": round(median(values), 1) if sufficient else None,
                "min_degrees": round(min(values), 1), "max_degrees": round(max(values), 1),
                "sample_count": len(values), "span_seconds": round(span, 2),
                "coverage_percent": round(100 * len(values) / len(samples)),
                "status": "measured" if sufficient else "insufficient_samples",
            })
        return {
            "method": "median_final_accepted_second", "window_seconds": 1.0,
            "sample_count": len(samples), "rows": rows,
            "variants": sorted({s["variant"] for s in samples if s["variant"]}),
            "reference_status": "See the separate experimental reference comparison",
        }

    def _summarize_hold_assessment(self, assessment):
        """Summarize each displayed form check across the stable hold window."""
        samples = list(self._hold_check_history)
        if not samples:
            assessment["stable_evidence_frames"] = 0
            return assessment
        by_label = {}
        for frame_checks in samples:
            for check in frame_checks:
                by_label.setdefault(check["label"], []).append(check["status"])
        summary = []
        for check in assessment.get("checks", []):
            statuses = by_label.get(check["label"], [])
            met = statuses.count("met")
            adjust = statuses.count("adjust")
            unavailable = statuses.count("unavailable")
            observed = met + adjust
            item = dict(check)
            item.update({
                "status": "unavailable" if not observed else "met" if met / observed >= 0.8 else "adjust",
                "met_frames": met,
                "adjust_frames": adjust,
                "unavailable_frames": unavailable,
                "met_percent": round(100 * met / observed) if observed else None,
            })
            summary.append(item)
        assessment["checks"] = summary
        assessment["stable_evidence_frames"] = len(samples)
        return assessment

    def _make_round_report(self, duration_seconds):
        posture_reports = list(self._posture_reports)
        checks = [check for posture in posture_reports for check in posture["checks"]]
        met = sum(check.get("status") == "met" for check in checks)
        adjust = sum(check.get("status") == "adjust" for check in checks)
        unavailable = sum(check.get("status") == "unavailable" for check in checks)
        assessable = met + adjust
        total = met + adjust + unavailable
        limitations = list(dict.fromkeys(
            limitation
            for posture in posture_reports
            for limitation in posture.get("limitations", [])
        ))
        limitations.append(
            "This is an approximate webcam-based landmark estimate, not a medical or expert yoga assessment."
        )
        return {
            "format_version": 5,
            "hold_method": "time_in_accepted_pose",
            "sequence_name": "Surya Namaskar",
            "completed_postures": len(posture_reports),
            "duration_seconds": round(max(0.0, float(duration_seconds or 0.0)), 2),
            "estimate_percent": round(100 * met / assessable) if assessable else None,
            "tracking_coverage_percent": round(100 * assessable / total) if total else 0,
            "checks_met": met,
            "checks_to_adjust": adjust,
            "checks_unavailable": unavailable,
            "postures": posture_reports,
            "limitations": limitations,
        }

    def _matches(self, index, m):
        knee, elbow, torso = m["knee"], m["elbow"], m["torso_tilt"]

        def reliable_sides(metric):
            available = {
                side: m[f"{side}_{metric}"]
                for side in SIDE_JOINTS
                if m[f"{side}_{metric}"] is not None
            }
            if not available:
                return []
            preferred_side = m.get("active_side")
            preferred = available.get(preferred_side)
            if len(available) == 2 and m["both_sides_visible"]:
                values = list(available.values())
                # Use both sides when their estimates agree; if they diverge,
                # trust the side with the higher landmark visibility.
                if abs(values[0] - values[1]) <= 35:
                    return values
            if preferred is not None:
                return [preferred]
            best_side = max(available, key=lambda side: m.get(f"{side}_quality", 0.0))
            return [available[best_side]]

        def select_front_leg(bent_candidates):
            # Hand proximity identifies the foot beside the hands as the front
            # foot, independent of whether MediaPipe calls that limb left/right.
            distances = m.get("ankle_hand_distance_by_side", {})
            usable = [
                (side, value) for side, value in bent_candidates
                if distances.get(side) is not None
            ]
            return min(usable, key=lambda pair: distances[pair[0]]) if usable else min(bent_candidates, key=lambda pair: pair[1])

        visible_knees = reliable_sides("knee")
        visible_elbows = reliable_sides("elbow")
        straight_knees = bool(visible_knees) and all(_within_angle(value, ANGLE_RANGES[index + 1].get("knee", (145, 180))) for value in visible_knees)
        upright = _within_angle(torso, ANGLE_RANGES[index + 1].get("torso", (0, 28)))
        elbows_straight = bool(visible_elbows) and all(_within_angle(value, ANGLE_RANGES[index + 1].get("elbow", (140, 180))) for value in visible_elbows)

        if index == 0:
            if m.get("hands_at_chest") is None or m.get("hands_together") is None or m.get("prayer_elbows_bent") is None:
                return False, "Keep both wrists and your bent arms visible at chest height.", None
            if not (m["hands_at_chest"] and m["hands_together"] and m["prayer_elbows_bent"]):
                return False, "Bend your elbows and bring your palms together in front of your chest.", None
            return upright and straight_knees, "Stand tall with your palms together at your chest.", None
        if index == 11:
            hands_together = m["hands_together"] is not False
            good = upright and straight_knees and m["hands_at_chest"] and hands_together
            return good, "Stand upright with your hands at chest height.", None
        if index == 10:
            # Step 11 uses the clearer side and tolerates modest knee flexion;
            # overhead reach and a long visible arm are the deciding cues.
            side = m["active_side"]
            wrist_y = m.get(f"{side}_wrist_y") if side else None
            shoulder_y = m.get(f"{side}_shoulder_y") if side else None
            elbow_angle = m.get(f"{side}_elbow") if side else None
            knee_angle = m.get(f"{side}_knee") if side else None
            arm_scale = m.get(f"{side}_arm_scale") if side else None
            arm_margin = 0.22 * arm_scale if arm_scale is not None else None
            wrists_high = (
                wrist_y is not None and shoulder_y is not None and arm_margin is not None
                and wrist_y < shoulder_y - arm_margin
            )
            arm_long = _within_angle(elbow_angle, ANGLE_RANGES[11]["elbow"])
            legs_ready = knee_angle is None or _within_angle(knee_angle, ANGLE_RANGES[11]["knee"])
            good = wrists_high and arm_long and legs_ready
            if wrist_y is None or shoulder_y is None:
                cue = "Keep one shoulder, elbow, and wrist visible as you reach overhead."
            elif not wrists_high:
                cue = "Reach your hands clearly above your shoulders."
            elif not arm_long:
                cue = "Lengthen your visible arm as you reach upward."
            elif not legs_ready:
                cue = "Stand tall and lengthen your legs comfortably."
            else:
                cue = "Hold the overhead reach and lengthen gently upward."
            return good, cue, None
        if index == 1:
            arms = reliable_sides("arm_elevation")
            overhead = bool(arms) and all(_within_angle(value, ANGLE_RANGES[2]["arm_elevation"]) for value in arms)
            camera_reach = m.get("camera_overhead_reach") is True
            good = straight_knees and ((elbows_straight and overhead) or camera_reach)
            if not arms or not visible_elbows or not visible_knees:
                cue = "Keep your shoulder, elbow, wrist, hip, knee, and ankle visible."
            elif camera_reach:
                cue = "Hold your overhead reach." if straight_knees else "Keep your knees comfortably extended."
            elif not overhead:
                cue = "Reach your upper arms overhead relative to your torso."
            elif not elbows_straight:
                cue = "Lengthen your elbows comfortably as you reach overhead."
            elif not straight_knees:
                cue = "Keep your knees comfortably extended."
            else:
                cue = "Hold steady with arms overhead; keep any backbend comfortable."
            return good, cue, None
        if index in (2, 9):
            # Padahastasana needs a forward torso tilt AND hip flexion, distinct
            # from the upright raised-arm posture, plus extended visible knees.
            hip_values = reliable_sides("hip")
            forward_lean = m["signed_torso_lean"]
            hip_folded = bool(hip_values) and all(_within_angle(value, ANGLE_RANGES[index + 1]["fold_hip"]) for value in hip_values)
            deep_hip_hinge = bool(hip_values) and any(_within_angle(value, ANGLE_RANGES[index + 1]["deep_fold_hip"]) for value in hip_values)
            hands_reached_down = bool(m.get("wrists_below_hips"))
            fold_reached = (
                (forward_lean is not None and _within_angle(forward_lean, ANGLE_RANGES[index + 1]["torso_lean"]) and hip_folded)
                or (deep_hip_hinge and hands_reached_down)
            )
            knees_extended = bool(visible_knees) and all(_within_angle(value, ANGLE_RANGES[index + 1].get("knee", (145, 180))) for value in visible_knees)
            good = fold_reached and knees_extended
            if not hip_values:
                cue = "Keep your face, shoulder, hip, and knee visible so the camera can read your direction."
            elif forward_lean is None and not deep_hip_hinge:
                cue = "Keep your shoulder and hip visible as you fold forward."
            elif forward_lean is not None and forward_lean < 0 and not deep_hip_hinge:
                cue = "You are leaning backward; bend forward toward your feet for this posture."
            elif not fold_reached:
                cue = "Fold farther forward from your hips; keep your hands reaching toward your legs."
            elif not knees_extended:
                cue = "Keep your legs long, with only a soft bend in your knees."
            else:
                cue = "Hold the forward fold comfortably; reach toward your shins or feet."
            return good, cue, None
        if index == 8:
            knee_angles = m["knee_image_by_side"]
            knee_visibility = m["knee_visibility_by_side"]
            available = {
                side: (
                    knee_angles.get(side)
                    if knee_angles.get(side) is not None
                    else m["knee_lunge_by_side"].get(side)
                )
                for side in SIDE_JOINTS
                if knee_angles.get(side) is not None or m["knee_lunge_by_side"].get(side) is not None
            }
            bent = [
                (side, angle) for side, angle in available.items()
                if _within_angle(angle, ANGLE_RANGES[9]["front_knee"])
            ]
            low_front = m.get("low_lunge_front")
            if low_front:
                hips_low = _within_angle(m.get(f"{low_front}_hip_shoulder_ratio"), (-0.60, 1.01))
                cue = "Hold the return lunge." if hips_low else "Lower your hips into a steady lunge."
                return hips_low, cue, low_front
            # Do not guess the lunge's front side from whichever body side is
            # currently clearer. If no bent knee is identified, this frame is
            # not yet a lunge candidate and cannot establish a side.
            side = select_front_leg(bent)[0] if bent else None
            clear_knees = {
                candidate for candidate in SIDE_JOINTS
                if m["knee_by_side"][candidate] is not None
                and knee_visibility[candidate] >= MIN_VISIBILITY
            }
            both_knees_clear = len(clear_knees) == 2
            back_side = next((candidate for candidate in available if candidate != side), None)
            back_angle = available.get(back_side) if back_side else None
            other_straight = back_angle is not None and _within_angle(back_angle, ANGLE_RANGES[9]["back_knee"])
            distances = m.get("ankle_hand_distance_by_side", {})
            front_distance = distances.get(side) if side else None
            back_distance = distances.get(back_side) if back_side else None
            front_foot_by_hands = (
                front_distance is None or back_distance is None
                or front_distance + 0.15 < back_distance
            )
            hip_position = m.get(f"{side}_hip_shoulder_ratio") if side else None
            hips_low = hip_position is not None and hip_position >= -0.60

            long_back_leg = (other_straight and front_foot_by_hands) or not both_knees_clear
            good = bool(bent) and long_back_leg and hips_low
            if not bent:
                cue = "Bring one foot forward and bend its knee beside your hands."
            elif both_knees_clear and not other_straight:
                cue = "Reach the back leg longer; keep its knee comfortably straight."
            elif both_knees_clear and not front_foot_by_hands:
                cue = "Place your hands beside the bent front foot and reach the other leg back."
            elif not hips_low:
                cue = "Lower your hips into a steady lunge."
            else:
                cue = "Hold the lunge with the front knee bent and the other leg reaching back."
            return good, cue, side
        if index == 3:
            low_front = m.get("low_lunge_front")
            if low_front and _within_angle(m.get(f"{low_front}_hip_shoulder_ratio"), (-0.60, 1.01)):
                return True, "Hold the low lunge with your hands beside your front foot.", low_front
            # Judge each knee by its own landmark confidence. The whole-body
            # left/right visibility flag can be true in side view even when the
            # far knee is occluded; only require a straight back knee when both
            # knee landmarks themselves are reliable.
            knee_visibility = m["knee_visibility_by_side"]
            clear_knees = {
                side for side, value in m["knee_by_side"].items()
                if value is not None and knee_visibility[side] >= MIN_VISIBILITY
            }
            available = {
                side: (
                    m["knee_image_by_side"].get(side)
                    if m["knee_image_by_side"].get(side) is not None
                    else m["knee_by_side"][side]
                )
                for side in clear_knees
            }
            bent = [
                (side, value) for side, value in available.items()
                if _within_angle(value, ANGLE_RANGES[4]["front_knee"])
            ]
            # Keep the return lunge side-agnostic until a bent front knee is
            # actually found; the first lunge records the user's chosen leg.
            side = select_front_leg(bent)[0] if bent else None
            back_side = next((candidate for candidate in available if candidate != side), None)
            back_angle = available.get(back_side) if back_side else None
            other_straight = back_angle is not None and _within_angle(back_angle, ANGLE_RANGES[4]["back_knee"])
            distances = m.get("ankle_hand_distance_by_side", {})
            front_distance = distances.get(side) if side else None
            back_distance = distances.get(back_side) if back_side else None
            front_foot_by_hands = (
                front_distance is None or back_distance is None
                or front_distance + 0.15 < back_distance
            )
            hip_position = m.get(f"{side}_hip_shoulder_ratio") if side else None
            hips_low = hip_position is not None and hip_position >= -0.60
            both_knees_clear = len(clear_knees) == 2
            long_back_leg = (other_straight and front_foot_by_hands) or not both_knees_clear
            good = bool(bent) and long_back_leg and hips_low
            if not bent:
                cue = "Bend the front knee beside your hands and reach the other leg back."
            elif both_knees_clear and not other_straight:
                cue = "Reach the back leg longer; keep its knee comfortably straight."
            elif both_knees_clear and not front_foot_by_hands:
                cue = "Place your hands beside the bent front foot and reach the other leg back."
            elif not hips_low:
                cue = "Lower your hips into a steady lunge."
            else:
                cue = "Hold a steady lunge with the front knee bent and the other leg reaching back."
            return good, cue, side
        if index == 4:
            side = m.get("active_side")
            angle = m.get(f"{side}_v_angle") if side else m.get("shoulder_hip_ankle")
            hip_offset = m.get(f"{side}_hip_shoulder_ratio") if side else m.get("hip_shoulder_ratio")
            body_visible = m["hip_height"] is not None and m["shoulder_height"] is not None
            # Step 5 appears as either a straight plank or an inverted V in
            # common Surya Namaskar sequences. Identify the shape from the
            # hip's normalized height, then apply that shape's own checks.
            mountain_candidate = hip_offset is not None and hip_offset < -0.05
            m["step5_variant"] = "mountain" if mountain_candidate else "plank"
            if mountain_candidate:
                elbow_angle = m.get(f"{side}_elbow") if side else None
                arms_extended = _within_angle(elbow_angle, ANGLE_RANGES[8]["elbow"])
                inverted_v = _within_angle(angle, ANGLE_RANGES[8]["inverted_v"])
                if not body_visible or hip_offset is None or angle is None:
                    cue = "Keep your shoulder, hip, and ankle visible from the side."
                elif not arms_extended:
                    cue = "Lengthen your arms and keep your elbows comfortably straight."
                elif not inverted_v:
                    cue = "Press the floor away and shape a clear inverted V."
                else:
                    cue = "Hold the inverted V steadily, pressing through your hands."
                return bool(body_visible and hip_offset < -0.05 and arms_extended and inverted_v), cue, side

            knees_extended = bool(visible_knees) and all(
                _within_angle(value, ANGLE_RANGES[5]["plank_knee"]) for value in visible_knees
            )
            plank_line = _within_angle(angle, ANGLE_RANGES[5]["plank_line"])
            hips_level = hip_offset is not None and -0.20 <= hip_offset <= 0.35
            plank = body_visible and plank_line and hips_level and elbows_straight and knees_extended
            good = plank
            if not body_visible or angle is None:
                cue = "Keep your shoulders, hips, and ankles visible from the side."
            elif not elbows_straight:
                cue = "Lengthen your arms and keep your elbows comfortably straight."
            elif not knees_extended:
                cue = "Reach your legs back and keep your knees comfortably straight."
            elif not plank_line:
                cue = "Align your shoulders, hips, and ankles in a steady plank."
            elif not hips_level:
                cue = "Keep your hips level with your shoulders and ankles."
            else:
                cue = "Hold your plank steadily, keeping your body in one long line."
            return good, cue, None
        if index == 7:
            # Step 8 is checked independently: clearer side, high hips, straight arms,
            # and an inverted-V shoulder/hip/ankle chain. Knees may stay softly bent.
            side = m["active_side"]
            elbow_angle = m.get(f"{side}_elbow") if side else None
            chain_angle = m.get(f"{side}_v_angle") if side else None
            shoulder_y = m.get(f"{side}_shoulder_y") if side else None
            hip_y = m.get(f"{side}_hip_y") if side else None
            hip_position = m.get(f"{side}_hip_shoulder_ratio") if side else None
            hips_high = hip_position is not None and hip_position < -0.05
            arms_extended = _within_angle(elbow_angle, ANGLE_RANGES[8]["elbow"])
            inverted_v = _within_angle(chain_angle, ANGLE_RANGES[8]["inverted_v"])
            good = hips_high and arms_extended and inverted_v
            if shoulder_y is None or hip_y is None:
                cue = "Keep your shoulder, hip, and ankle visible from the side."
            elif not hips_high:
                cue = "Press the floor away and lift your hips back and up."
            elif not arms_extended:
                cue = "Lengthen your arms and keep your elbows comfortably straight."
            elif not inverted_v:
                cue = "Send your chest back and shape a clear inverted V."
            else:
                cue = "Hold the inverted V; keep pressing through your hands."
            return good, cue, None
        if index == 5:
            bent_elbows = bool(visible_elbows) and all(
                _within_angle(value, ANGLE_RANGES[6]["elbow"]) for value in visible_elbows
            )
            # The knees must be visible, but their estimated bend varies widely
            # by flexibility, camera angle, and whether the legs overlap.
            knee_landmarks_visible = bool(visible_knees)
            hip_offset = m.get("hip_shoulder_ratio")
            hips_near_chest_level = hip_offset is not None and -0.40 <= hip_offset <= 0.20
            torso_lowered = _within_angle(torso, ANGLE_RANGES[6]["torso"])
            good = bent_elbows and knee_landmarks_visible and hips_near_chest_level and torso_lowered
            if not visible_elbows:
                cue = "Keep one shoulder, elbow, and wrist clearly visible from the side."
            elif not bent_elbows:
                cue = "Bend your elbows and lower your chest toward the mat."
            elif not knee_landmarks_visible:
                cue = "Move so the camera can see at least one knee."
            elif hip_offset is None:
                cue = "Keep your shoulder and hip visible while you lower with control."
            elif not hips_near_chest_level:
                cue = "Lower your chest while keeping your hips gently lifted, not high like a plank."
            elif not torso_lowered:
                cue = "Bring your chest and chin closer to the mat with control."
            else:
                cue = "Hold knees, chest, and chin near the mat; keep your hips gently lifted."
            return good, cue, None
        if index == 6:
            # Cobra uses independent chest-rise, hip-extension, and arm-support cues.
            side = m["active_side"]
            hip_angle = m.get(f"{side}_hip") if side else None
            elbow_angle = m.get(f"{side}_elbow") if side else None
            shoulder_y = m.get(f"{side}_shoulder_y") if side else None
            hip_y = m.get(f"{side}_hip_y") if side else None
            chest_rise = hip_y - shoulder_y if hip_y is not None and shoulder_y is not None else None
            hip_position = m.get(f"{side}_hip_shoulder_ratio") if side else None
            chest_lifted = hip_position is not None and hip_position >= 0.18
            hips_extended = _within_angle(hip_angle, ANGLE_RANGES[7]["hip"])
            arms_supporting = _within_angle(elbow_angle, ANGLE_RANGES[7]["elbow"])
            good = chest_lifted and hips_extended and arms_supporting
            if chest_rise is None or hip_angle is None:
                cue = "Keep your shoulder and hip visible from the side."
            elif not chest_lifted:
                cue = "Lift your chest clearly while keeping your pelvis low."
            elif not hips_extended:
                cue = "Lengthen your front hips and lift from your chest without forcing your back."
            elif not arms_supporting:
                cue = "Place your palms beside your chest and support the lift through your arms."
            else:
                cue = "Hold the comfortable chest lift; keep your pelvis low and breathe."
            return good, cue, None
        return False, "Move into the next posture.", None

    def _build_assessment(self, index, metrics, *, candidate_match, stable, front_side=None):
        """Describe the current step's existing checks without changing its pass rules."""
        checks = []

        def add(label, value, passed=None, target=None):
            if value is None:
                status = "unavailable"
            else:
                passed_value = bool(value) if passed is None else bool(passed)
                status = "met" if passed_value else "adjust"
            checks.append({
                "label": label,
                "status": status,
                "target": target,
            })

        def in_range(label, value, band):
            add(label, value, _within_angle(value, band), f"{band[0]}–{band[1]}°")

        def reliable_values(metric):
            available = {
                side: metrics.get(f"{side}_{metric}")
                for side in SIDE_JOINTS
                if metrics.get(f"{side}_{metric}") is not None
            }
            if len(available) == 2 and metrics.get("both_sides_visible"):
                values = list(available.values())
                if abs(values[0] - values[1]) <= 35:
                    return list(available.items())
            preferred = metrics.get("active_side")
            if preferred in available:
                return [(preferred, available[preferred])]
            return [max(available.items(), key=lambda item: metrics.get(f"{item[0]}_quality", 0.0))] if available else []

        def check_sides(label, metric, band):
            values = reliable_values(metric)
            if not values:
                add(label, None, target=f"{band[0]}–{band[1]}°")
            else:
                add(label, all(_within_angle(value, band) for _, value in values), target=f"{band[0]}–{band[1]}°")

        def check_bool(label, value):
            add(label, value)

        if metrics.get("active_side") is None:
            tracking_status = "unassessable"
        else:
            step = index + 1
            if step in (1, 12):
                in_range("Torso upright", metrics.get("torso_tilt"), ANGLE_RANGES[step]["torso"])
                check_sides("Knees comfortably extended", "knee", ANGLE_RANGES[step]["knee"])
                side = metrics.get("active_side")
                hands_inputs = (
                    metrics.get(f"{side}_wrist_x") if side else None,
                    metrics.get(f"{side}_wrist_y") if side else None,
                    metrics.get(f"{side}_shoulder_y") if side else None,
                    metrics.get(f"{side}_hip_y") if side else None,
                    metrics.get(f"{side}_torso_scale") if side else None,
                )
                check_bool("Hands near chest", metrics.get("hands_at_chest") if all(value is not None for value in hands_inputs) else None)
                check_bool("Palms together", metrics.get("hands_together"))
                if step == 1:
                    check_bool("Elbows bent", metrics.get("prayer_elbows_bent"))
            elif step == 2:
                check_sides("Knees comfortably extended", "knee", ANGLE_RANGES[2]["knee"])
                check_sides("Elbows long", "elbow", ANGLE_RANGES[2]["elbow"])
                check_sides("Upper arms overhead relative to torso", "arm_elevation", ANGLE_RANGES[2]["arm_elevation"])
                if metrics.get("camera_overhead_reach") is not None:
                    check_bool("Visible arm reaches overhead (camera view)", metrics["camera_overhead_reach"])
            elif step == 11:
                side = metrics.get("active_side")
                wrist_y = metrics.get(f"{side}_wrist_y") if side else None
                shoulder_y = metrics.get(f"{side}_shoulder_y") if side else None
                arm_scale = metrics.get(f"{side}_arm_scale") if side else None
                wrists_high = (
                    wrist_y < shoulder_y - 0.22 * arm_scale
                    if wrist_y is not None and shoulder_y is not None and arm_scale is not None else None
                )
                check_bool("Hands reach overhead", wrists_high)
                in_range("Visible elbow stays long", metrics.get(f"{side}_elbow") if side else None, ANGLE_RANGES[11]["elbow"])
                knee = metrics.get(f"{side}_knee") if side else None
                add("Legs stay comfortably extended", _within_angle(knee, ANGLE_RANGES[11]["knee"]) if knee is not None else None, target=f"{ANGLE_RANGES[11]['knee'][0]}–{ANGLE_RANGES[11]['knee'][1]}°")
            elif step in (3, 10):
                lean = metrics.get("signed_torso_lean")
                hips = reliable_values("hip")
                fold_band = ANGLE_RANGES[step]["fold_hip"]
                deep_band = ANGLE_RANGES[step]["deep_fold_hip"]
                torso_band = ANGLE_RANGES[step]["torso_lean"]
                hip_folded = bool(hips) and all(_within_angle(value, fold_band) for _, value in hips)
                deep_hinge = bool(hips) and any(_within_angle(value, deep_band) for _, value in hips)
                lean_ok = _within_angle(lean, torso_band)
                hands_low = metrics.get("wrists_below_hips")
                fold_shape = (lean_ok and hip_folded) or (deep_hinge and hands_low is True)
                hands_low_available = hands_low is not None
                fold_available = bool(hips) and (lean is not None or hands_low_available)
                add("Forward fold from the hips", fold_shape if fold_available else None, target="Torso lean + hip hinge")
                check_sides("Knees comfortably extended", "knee", ANGLE_RANGES[step]["knee"])
            elif step in (4, 9):
                # Lunge diagnostics use the detected front-leg candidate only.
                # Falling back to the generally clearer side can label the
                # wrong knee as the front knee while the user is transitioning.
                side = front_side
                image_angles = metrics.get("knee_image_by_side", {})
                lunge_angles = metrics.get("knee_lunge_by_side", {})
                front_knee = (
                    image_angles.get(side) if image_angles.get(side) is not None
                    else lunge_angles.get(side)
                ) if side else None
                low_lunge = side is not None and side == metrics.get("low_lunge_front")
                if low_lunge:
                    front_knee = metrics["low_lunge_front_angle"]
                in_range("Automatically detected front knee bends", front_knee, ANGLE_RANGES[step]["front_knee"])
                opposite = ("right" if side == "left" else "left") if side else None
                back_knee = (
                    image_angles.get(opposite) if image_angles.get(opposite) is not None
                    else lunge_angles.get(opposite)
                ) if opposite else None
                if low_lunge:
                    check_bool("Rear knee lowered with shin reaching back", True)
                else:
                    in_range("Other leg reaches back", back_knee, ANGLE_RANGES[step]["back_knee"])
                distances = metrics.get("ankle_hand_distance_by_side", {})
                front_distance = distances.get(side) if side else None
                back_distance = distances.get(opposite) if opposite else None
                foot_near_hands = (
                    front_distance + 0.15 < back_distance
                    if front_distance is not None and back_distance is not None else None
                )
                check_bool("Front foot is beside the hands", foot_near_hands)
                hip_position = metrics.get(f"{side}_hip_shoulder_ratio") if side else None
                hips_low = hip_position >= -0.60 if hip_position is not None else None
                check_bool("Hips lower into the lunge", hips_low)
            elif step == 5:
                body_visible = metrics.get("hip_height") is not None and metrics.get("shoulder_height") is not None
                side = metrics.get("active_side")
                angle = metrics.get(f"{side}_v_angle") if side else metrics.get("shoulder_hip_ankle")
                hip_offset = metrics.get(f"{side}_hip_shoulder_ratio") if side else metrics.get("hip_shoulder_ratio")
                if metrics.get("step5_variant") == "mountain":
                    elbow = metrics.get(f"{side}_elbow") if side else None
                    shape_available = body_visible and angle is not None and hip_offset is not None
                    add("Hips lift into the inverted V", hip_offset < -0.05 if shape_available else None, target="Hips higher than shoulders")
                    in_range("Arms stay extended", elbow, ANGLE_RANGES[8]["elbow"])
                    in_range("Body forms an inverted V", angle, ANGLE_RANGES[8]["inverted_v"])
                else:
                    arms = reliable_values("elbow")
                    arms_ok = bool(arms) and all(_within_angle(value, ANGLE_RANGES[5]["elbow"]) for _, value in arms)
                    shape_available = body_visible and angle is not None and hip_offset is not None
                    plank = (
                        shape_available and _within_angle(angle, ANGLE_RANGES[5]["plank_line"])
                        and -0.20 <= hip_offset <= 0.35 and arms_ok
                    )
                    add("Body line stays in plank", plank if shape_available else None, target="Shoulder–hip–ankle 145–180°; hips level")
                    check_bool("Arms support the pose", arms_ok if arms else None)
                    knees = reliable_values("knee")
                    knee_ok = bool(knees) and all(_within_angle(value, ANGLE_RANGES[5]["plank_knee"]) for _, value in knees)
                    add("Legs stay long in plank", knee_ok if plank else None)
            elif step == 6:
                elbows = reliable_values("elbow")
                elbow_ok = bool(elbows) and all(_within_angle(value, ANGLE_RANGES[6]["elbow"]) for _, value in elbows)
                add("Elbows bend as you lower", elbow_ok if elbows else None)
                knees = reliable_values("knee")
                check_bool("At least one knee is visible", bool(knees) if knees else None)
                offset = metrics.get("hip_shoulder_ratio")
                check_bool("Hips stay slightly lifted", -0.40 <= offset <= 0.20 if offset is not None else None)
                in_range("Torso lowers with control", metrics.get("torso_tilt"), ANGLE_RANGES[6]["torso"])
            elif step == 7:
                side = metrics.get("active_side")
                hip_position = metrics.get(f"{side}_hip_shoulder_ratio") if side else None
                chest_lifted = hip_position >= 0.18 if hip_position is not None else None
                check_bool("Chest lifts while pelvis stays low", chest_lifted)
                in_range("Hip line stays comfortable", metrics.get(f"{side}_hip") if side else None, ANGLE_RANGES[7]["hip"])
                in_range("Arms support the lift", metrics.get(f"{side}_elbow") if side else None, ANGLE_RANGES[7]["elbow"])
            elif step == 8:
                side = metrics.get("active_side")
                hip_position = metrics.get(f"{side}_hip_shoulder_ratio") if side else None
                check_bool("Hips lift back and up", hip_position < -0.05 if hip_position is not None else None)
                in_range("Arms stay extended", metrics.get(f"{side}_elbow") if side else None, ANGLE_RANGES[8]["elbow"])
                in_range("Body forms an inverted V", metrics.get(f"{side}_v_angle") if side else None, ANGLE_RANGES[8]["inverted_v"])

            missing = sum(check["status"] == "unavailable" for check in checks)
            tracking_status = (
                "unassessable" if checks and missing == len(checks)
                else "limited" if missing
                else "clear"
            )

        return {
            "tracking_status": tracking_status,
            "pose_status": "holding_candidate" if stable else "candidate" if candidate_match else "not_matched",
            "form_status": "holding" if stable and candidate_match else "pose_candidate" if candidate_match else "adjust_or_transition",
            "tracking_quality": round(float(metrics.get("side_quality", 0.0)), 2),
            "assessable_checks": sum(check["status"] != "unavailable" for check in checks),
            "total_checks": len(checks),
            "checks": checks,
            "variant": metrics.get("step5_variant") if index == 4 else None,
            "limitations": ["Floor contact is estimated from landmarks and cannot be confirmed by this camera."] if index == 5 else [],
        }

    def _measure(self, landmarks, image, world, image_aspect=1.0):
        def visible(indices):
            return all(self._visibility(landmarks[index]) >= MIN_VISIBILITY for index in indices)

        def angle(points, indices, min_visibility=MIN_VISIBILITY):
            if not all(self._visibility(landmarks[index]) >= min_visibility for index in indices):
                return None
            a, b, c = indices
            va = tuple(points[a][i] - points[b][i] for i in range(3))
            vc = tuple(points[c][i] - points[b][i] for i in range(3))
            mag_a = math.sqrt(sum(value * value for value in va))
            mag_c = math.sqrt(sum(value * value for value in vc))
            if mag_a < 1e-8 or mag_c < 1e-8:
                return None
            cosine = sum(va[i] * vc[i] for i in range(3)) / (mag_a * mag_c)
            return math.degrees(math.acos(max(-1.0, min(1.0, cosine))))

        # Aspect-corrected camera-plane points give a direct side-view angle
        # for lunges when the monocular 3D depth estimate bends an occluded leg.
        image_points = [(x * image_aspect, y, 0.0) for x, y, _z in image]

        def torso_angle(points, indices):
            if not visible(indices):
                return None
            shoulder, hip = indices
            dx = points[shoulder][0] - points[hip][0]
            dy = abs(points[shoulder][1] - points[hip][1])
            dz = points[shoulder][2] - points[hip][2]
            return math.degrees(math.atan2(math.sqrt(dx * dx + dz * dz), max(dy, 1e-6)))

        def image_distance(first, second):
            return math.hypot(image[first][0] - image[second][0], image[first][1] - image[second][1])

        def hand_distance_for_ankle(ankle, shoulder, hip):
            wrists = [
                wrist for wrist in (LEFT_WRIST, RIGHT_WRIST)
                if self._visibility(landmarks[wrist]) >= MIN_VISIBILITY
            ]
            if not wrists or not visible((shoulder, hip, ankle)):
                return None
            torso_scale = math.hypot(
                (image[shoulder][0] - image[hip][0]) * image_aspect,
                image[shoulder][1] - image[hip][1],
            )
            if torso_scale <= 1e-6:
                return None
            distance = min(
                math.hypot(
                    (image[ankle][0] - image[wrist][0]) * image_aspect,
                    image[ankle][1] - image[wrist][1],
                )
                for wrist in wrists
            )
            return distance / torso_scale

        values = {}
        for side, (shoulder, elbow, wrist, hip, knee, ankle) in SIDE_JOINTS.items():
            values[f"{side}_arm_elevation"] = angle(world, (hip, shoulder, elbow))
            values[f"{side}_elbow"] = angle(world, (shoulder, elbow, wrist))
            values[f"{side}_hip"] = angle(world, (shoulder, hip, knee))
            values[f"{side}_knee"] = angle(world, (hip, knee, ankle))
            values[f"{side}_knee_image"] = angle(image_points, (hip, knee, ankle))
            values[f"{side}_knee_lunge"] = angle(world, (hip, knee, ankle), min_visibility=0.25)
            values[f"{side}_knee_visibility"] = min(self._visibility(landmarks[i]) for i in (hip, knee, ankle))
            values[f"{side}_ankle_hand_distance"] = hand_distance_for_ankle(ankle, shoulder, hip)
            values[f"{side}_v_angle"] = angle(world, (shoulder, hip, ankle))
            values[f"{side}_torso"] = torso_angle(world, (shoulder, hip))
            values[f"{side}_arm_scale"] = (
                image_distance(shoulder, elbow) + image_distance(elbow, wrist)
                if visible((shoulder, elbow, wrist)) else None
            )
            values[f"{side}_torso_scale"] = image_distance(shoulder, hip) if visible((shoulder, hip)) else None
            values[f"{side}_shoulder_y"] = image[shoulder][1] if visible((shoulder, hip)) else None
            values[f"{side}_hip_y"] = image[hip][1] if visible((shoulder, hip)) else None
            values[f"{side}_wrist_y"] = image[wrist][1] if visible((shoulder, elbow, wrist)) else None
            values[f"{side}_wrist_x"] = image[wrist][0] if visible((shoulder, elbow, wrist)) else None
            values[f"{side}_quality"] = sum(self._visibility(landmarks[i]) for i in SIDE_JOINTS[side]) / 6

        active_side = max(SIDE_JOINTS, key=lambda side: values[f"{side}_quality"])

        # Cache facing direction while upright, then distinguish forward folding
        # from backward leaning using signed torso lean toward the face direction.
        shoulder_index = SIDE_JOINTS[active_side][0]
        hip_index = SIDE_JOINTS[active_side][3]
        if (self.step_index == 0 or (self.step_index == 1 and self._facing_direction is None)) and visible((0, shoulder_index)):
            face_x = world[0][0] - world[shoulder_index][0]
            face_z = world[0][2] - world[shoulder_index][2]
            face_length = math.hypot(face_x, face_z)
            if face_length >= 0.03:
                self._facing_direction = (face_x / face_length, face_z / face_length)

        signed_torso_lean = None
        if self._facing_direction is not None and visible((shoulder_index, hip_index)):
            torso_x = world[shoulder_index][0] - world[hip_index][0]
            torso_z = world[shoulder_index][2] - world[hip_index][2]
            forward_projection = torso_x * self._facing_direction[0] + torso_z * self._facing_direction[1]
            vertical_span = abs(world[shoulder_index][1] - world[hip_index][1])
            signed_torso_lean = math.degrees(math.atan2(forward_projection, max(vertical_span, 1e-6)))
        both_clear = min(values["left_quality"], values["right_quality"]) >= 0.65

        def choose(name):
            left, right = values[f"left_{name}"], values[f"right_{name}"]
            if left is not None and right is not None and both_clear and abs(left - right) <= 35:
                return (left + right) / 2
            preferred = values[f"{active_side}_{name}"]
            if preferred is not None:
                return preferred
            if left is not None:
                return left
            return right

        shoulder_y = values[f"{active_side}_shoulder_y"]
        hip_y = values[f"{active_side}_hip_y"]
        wrist_y = values[f"{active_side}_wrist_y"]
        wrist_x = values[f"{active_side}_wrist_x"]
        chest_y = shoulder_y + (hip_y - shoulder_y) * 0.32 if shoulder_y is not None and hip_y is not None else None
        visible_arms = [
            side for side in SIDE_JOINTS
            if values[f"{side}_wrist_y"] is not None and values[f"{side}_shoulder_y"] is not None
        ]
        if not both_clear and active_side in visible_arms:
            visible_arms = [active_side]
        def arm_reach_clear(side, fraction):
            arm_scale = values[f"{side}_arm_scale"]
            shoulder_level = values[f"{side}_shoulder_y"]
            wrist_level = values[f"{side}_wrist_y"]
            return (
                arm_scale is not None and shoulder_level is not None and wrist_level is not None
                and wrist_level < shoulder_level - arm_scale * fraction
            )

        wrists_above = bool(visible_arms) and all(arm_reach_clear(side, 0.38) for side in visible_arms)
        active_shoulder = SIDE_JOINTS[active_side][0]
        active_torso_scale = values[f"{active_side}_torso_scale"]
        hands_at_chest = (
            wrist_x is not None and chest_y is not None and active_torso_scale is not None
            and abs(wrist_x - image[active_shoulder][0]) < active_torso_scale * 1.0
            and abs(wrist_y - chest_y) < active_torso_scale * 0.9
        )
        wrists_both_clear = (
            self._visibility(landmarks[LEFT_WRIST]) >= 0.65
            and self._visibility(landmarks[RIGHT_WRIST]) >= 0.65
        )
        if visible((LEFT_WRIST, RIGHT_WRIST)) and wrists_both_clear:
            hands_together = (
                active_torso_scale is not None
                and math.dist(image[LEFT_WRIST], image[RIGHT_WRIST]) <= active_torso_scale * 0.8
            )
        else:
            hands_together = None

        prayer_elbows_bent = None
        if self.step_index == 0:
            hands_at_chest = hands_together = None
            # Use the camera plane with square-pixel distances. In side view
            # the wrists may overlap even when both arms hang by the hips.
            shoulder, _, _, hip, _, _ = SIDE_JOINTS[active_side]
            scale = math.dist(image_points[shoulder], image_points[hip])
            if visible((shoulder, hip, LEFT_WRIST, RIGHT_WRIST)) and scale > 1e-6:
                shoulders = [ids[0] for ids in SIDE_JOINTS.values() if visible((ids[0],))]
                centre_x = sum(image_points[i][0] for i in shoulders) / len(shoulders)
                hands_at_chest = all(
                    -0.12 <= (image_points[i][1] - image_points[shoulder][1]) / scale <= 0.55
                    and abs(image_points[i][0] - centre_x) <= 0.60 * scale
                    for i in (LEFT_WRIST, RIGHT_WRIST)
                )
                hands_together = math.dist(image_points[LEFT_WRIST], image_points[RIGHT_WRIST]) <= 0.32 * scale
                bends = [values[f"{side}_elbow"] for side in SIDE_JOINTS if values[f"{side}_elbow"] is not None]
                if bends:
                    prayer_elbows_bent = all(bend <= 135 for bend in bends)

        camera_overhead_reach = None
        if self.step_index == 1:
            shoulder, elbow_id, wrist, hip, _, _ = SIDE_JOINTS[active_side]
            if visible((hip, shoulder, elbow_id, wrist)):
                # Use a body-relative direction so a backbend still counts.
                # The wrist must extend past the elbow, excluding hands near the head.
                upper = angle(image_points, (hip, shoulder, elbow_id))
                reach = angle(image_points, (hip, shoulder, wrist))
                upper_length = math.dist(image_points[shoulder], image_points[elbow_id])
                reach_length = math.dist(image_points[shoulder], image_points[wrist])
                if upper is not None and reach is not None:
                    camera_overhead_reach = (
                        upper >= ANGLE_RANGES[2]["arm_elevation"][0]
                        and reach >= 135 and reach_length > upper_length
                    )

        low_lunge_front = None
        low_lunge_angle = None
        if self.step_index in (3, 8):
            for front, rear in (("left", "right"), ("right", "left")):
                _, _, _, hip, knee, ankle = SIDE_JOINTS[front]
                _, _, _, rear_hip, rear_knee, rear_ankle = SIDE_JOINTS[rear]
                front_angle = angle(image_points, (hip, knee, ankle), min_visibility=0.25)
                if not _within_angle(front_angle, ANGLE_RANGES[self.step_index + 1]["front_knee"]):
                    continue
                if not visible((hip, ankle, rear_hip, rear_knee, rear_ankle)):
                    continue
                scale = values[f"{rear}_torso_scale"]
                near = values[f"{front}_ankle_hand_distance"]
                far = values[f"{rear}_ankle_hand_distance"]
                if not scale or near is None or far is None:
                    continue
                # A lowered rear knee gives a near-horizontal shin behind the
                # hips, while the front ankle is on the opposite side.
                hx, hy, _ = image_points[rear_hip]
                kx, ky, _ = image_points[rear_knee]
                ax, ay, _ = image_points[rear_ankle]
                direction = 1 if image_points[ankle][0] > hx else -1
                if (near <= 0.85 and near + 0.15 < far
                        and direction * (image_points[ankle][0] - hx) > 0.25 * scale
                        and direction * (hx - kx) > 0.15 * scale
                        and direction * (kx - ax) > 0.25 * scale
                        and ky - hy > 0.20 * scale
                        and abs(ay - ky) <= 0.45 * abs(ax - kx)
                        and abs(image_points[ankle][1] - ky) <= 0.40 * scale):
                    low_lunge_front, low_lunge_angle = front, front_angle
                    break

        active_quality = values[f"{active_side}_quality"]
        return {
            **values,
            "active_side": active_side if active_quality >= MIN_VISIBILITY else None,
            "side_quality": round(active_quality, 2),
            "both_sides_visible": both_clear,
            "torso_tilt": choose("torso"),
            "signed_torso_lean": signed_torso_lean,
            "camera_overhead_reach": camera_overhead_reach,
            "low_lunge_front": low_lunge_front,
            "low_lunge_front_angle": low_lunge_angle,
            "elbow": choose("elbow"),
            "knee": choose("knee"),
            "hip": choose("hip"),
            "shoulder_hip_ankle": choose("v_angle"),
            "knee_by_side": {side: values[f"{side}_knee"] for side in SIDE_JOINTS},
            "knee_image_by_side": {side: values[f"{side}_knee_image"] for side in SIDE_JOINTS},
            "knee_lunge_by_side": {side: values[f"{side}_knee_lunge"] for side in SIDE_JOINTS},
            "knee_visibility_by_side": {side: values[f"{side}_knee_visibility"] for side in SIDE_JOINTS},
            "ankle_hand_distance_by_side": {side: values[f"{side}_ankle_hand_distance"] for side in SIDE_JOINTS},
            "shoulder_height": shoulder_y,
            "hip_height": hip_y,
            "hip_shoulder_ratio": (
                (hip_y - shoulder_y) / active_torso_scale
                if hip_y is not None and shoulder_y is not None and active_torso_scale and active_torso_scale > 1e-6
                else None
            ),
            **{
                f"{side}_hip_shoulder_ratio": (
                    (values[f"{side}_hip_y"] - values[f"{side}_shoulder_y"]) / values[f"{side}_torso_scale"]
                    if values[f"{side}_hip_y"] is not None and values[f"{side}_shoulder_y"] is not None
                    and values[f"{side}_torso_scale"] and values[f"{side}_torso_scale"] > 1e-6
                    else None
                )
                for side in SIDE_JOINTS
            },
            "wrists_above_shoulders": wrists_above,
            "wrists_below_hips": (
                wrist_y is not None and hip_y is not None and active_torso_scale is not None
                and wrist_y > hip_y + active_torso_scale * 0.20
            ),
            "prayer_elbows_bent": prayer_elbows_bent,
            "hands_at_chest": hands_at_chest,
            "hands_together": hands_together,
        }

    def _status(self, message, pose_detected=True):
        step = STEPS[min(self.step_index, len(STEPS) - 1)]
        return {
            "pose_detected": pose_detected,
            "step": step["number"],
            "step_name": step["name"],
            "step_label": step["label"],
            "cue": step["cue"],
            "rounds_completed": self.rounds_completed,
            "pose_matched": False,
            "awaiting_transition": False,
            "stable_seconds": 0.0,
            "hold_seconds": POSE_HOLD_SECONDS,
            "step_advanced": False,
            "round_completed": False,
            "sequence_completed": self.sequence_completed,
            "assessment": {
                "tracking_status": "unassessable",
                "pose_status": "not_matched",
                "checks": [],
            },
            "message": message,
        }

    @staticmethod
    def _pose_signature(image, side, step_index):
        indices = SIDE_JOINTS[side]
        # Wrists and elbows jitter or disappear against the legs in a forward fold.
        if step_index in (2, 9):
            indices = (indices[0], indices[3], indices[4], indices[5])
        elif step_index == 6:
            indices = (indices[0], indices[1], indices[2], indices[3])
        elif step_index == 10:
            indices = (indices[0], indices[1], indices[2], indices[3])
        elif step_index == 7:
            indices = (indices[0], indices[3], indices[4], indices[5])
        shoulder, _, _, hip, _, _ = SIDE_JOINTS[side]
        anchor_x, anchor_y = image[hip][0], image[hip][1]
        torso_scale = math.hypot(image[shoulder][0] - anchor_x, image[shoulder][1] - anchor_y)
        if torso_scale < 1e-6:
            torso_scale = REFERENCE_TORSO_SCALE
        return tuple(
            (image[index][axis] - (anchor_x if axis == 0 else anchor_y)) / torso_scale
            for index in indices for axis in (0, 1)
        )

    def _is_pose_settled(self, now, signature, step_index):
        self._stability_history.append((now, signature))
        while len(self._stability_history) > 1 and now - self._stability_history[0][0] > 0.7:
            self._stability_history.popleft()
        if len(self._stability_history) < 3 or now - self._stability_history[0][0] < HOLD_SETTLE_SECONDS:
            return False
        reference = self._stability_history[0][1]
        shifts = [
            math.hypot(signature[i] - reference[i], signature[i + 1] - reference[i + 1])
            for i in range(0, len(signature), 2)
        ]
        mean_shift = sum(shifts) / max(1, len(shifts))
        mean_pixels = 0.03 if step_index in (6, 7, 10) else (0.025 if step_index in (2, 9) else SETTLE_MEAN_SHIFT)
        max_pixels = 0.055 if step_index in (6, 7, 10) else (0.045 if step_index in (2, 9) else SETTLE_MAX_SHIFT)
        mean_limit = mean_pixels / REFERENCE_TORSO_SCALE
        max_limit = max_pixels / REFERENCE_TORSO_SCALE
        return mean_shift <= mean_limit and max(shifts, default=0.0) <= max_limit

    def _reset_hold(self):
        self._pose_since = None
        self._last_pose_at = None
        self._candidate_side = None
        self._stability_history.clear()
        self._hold_check_history.clear()
        self._angle_evidence.clear()

    @staticmethod
    def _visibility(point):
        return float(getattr(point, "visibility", 1.0) or 0.0)

    @staticmethod
    def _xyz(point):
        return (float(point.x), float(point.y), float(getattr(point, "z", 0.0) or 0.0))



