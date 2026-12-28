// One Heinzel's face in its state and its mood: the pose from the computed activity, the face from what happened to it
// (ADR 0221), drawn the same in every list and header.
import { HeinzelAvatar } from "@/components/HeinzelAvatar";
import { appearanceLook } from "@/heinzel/look";
import { type Activity, activityPose } from "./activity";
import { type HeinzelMood, knownMood, moodHere } from "./mood";

type Props = {
  appearance: Parameters<typeof appearanceLook>[0];
  activity?: Activity;
  mood?: HeinzelMood | null;
  /** An idle Heinzel looks awake in the chat you have open and dozes in a list. */
  awake?: boolean;
  className?: string;
};

export function ActivityFace({ appearance, activity, mood, awake = false, className }: Props) {
  return (
    <HeinzelAvatar
      view="bust"
      {...appearanceLook(appearance)}
      state={activityPose(activity, awake)}
      mood={awake ? moodHere(mood) : knownMood(mood)}
      className={className}
    />
  );
}
