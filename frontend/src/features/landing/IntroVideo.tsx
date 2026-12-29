import { Play } from "lucide-react";
import { useRef, useState } from "react";
import { focusRing } from "../../components/ui/Button";

const SRC = "/media/freightflow-intro.mp4";
const POSTER = "/media/freightflow-intro.jpg";

/** The one-minute product tour. Nothing downloads until the visitor presses play. */
export function IntroVideo() {
  const video = useRef<HTMLVideoElement>(null);
  const [started, setStarted] = useState(false);

  function play() {
    setStarted(true);
    void video.current?.play().catch(() => undefined);
  }

  return (
    <div className="relative aspect-video overflow-hidden rounded-[18px] bg-forest-950">
      <video
        ref={video}
        className="h-full w-full"
        src={SRC}
        poster={POSTER}
        preload="none"
        playsInline
        controls={started}
        aria-label="FreightFlow product tour, one minute, with captions and music and no narration"
      />
      {started ? null : (
        <button
          type="button"
          onClick={play}
          className={`group absolute inset-0 flex items-end justify-center bg-gradient-to-t from-forest-950/70 via-transparent to-transparent pb-[4%] transition ${focusRing} focus-visible:ring-inset`}
        >
          <span className="flex items-center gap-2 rounded-full bg-accent p-1.5 text-xs font-semibold text-accent-ink shadow-[0_18px_50px_rgba(0,0,0,.45)] transition group-hover:scale-[1.04] motion-reduce:transition-none sm:gap-3 sm:py-2.5 sm:pl-2.5 sm:pr-6 sm:text-sm">
            <span className="grid h-7 w-7 place-items-center rounded-full bg-accent-ink text-accent sm:h-9 sm:w-9"><Play className="h-3.5 w-3.5 translate-x-px fill-current sm:h-4 sm:w-4" /></span>
            <span className="sr-only sm:not-sr-only">Watch the 1-minute tour</span>
          </span>
        </button>
      )}
    </div>
  );
}
