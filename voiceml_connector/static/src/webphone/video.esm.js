import {
    Component,
    onMounted,
    onWillUnmount,
    proxy,
    signal,
    t,
    useProps,
} from "@odoo/owl";

// How often the pictures are looked up: a camera is added to, and taken off,
// a call by either side at any moment, and the SDK has no event for it.
const LOOK = 500;

/** Whether the caller asked for a video call, as Odoo's TwiML says it. */
export function isVideoCall(call) {
    return call.customParameters?.get?.("Video") === "true";
}

function isPlaying(track) {
    return track.kind === "video" && track.readyState === "live" && !track.muted;
}

/**
 * The pictures of a video call: the other party's, and the user's own over it.
 * Both elements are silent: the SDK plays the sound of the call.
 */
export class CallVideo extends Component {
    static template = "voiceml_connector.CallVideo";
    props = useProps({
        call: t.object(),
        meeting: t.object(),
        camera: t.string(),
    });

    remoteRef = signal.ref();
    localRef = signal.ref();

    setup() {
        this.state = proxy({remote: false});
        onMounted(() => {
            this.look();
            this.timer = setInterval(() => this.look(), LOOK);
        });
        onWillUnmount(() => {
            clearInterval(this.timer);
            this.show(this.remoteRef(), []);
            this.show(this.localRef(), []);
        });
    }

    look() {
        const {call, meeting} = this.props;
        const stream = call.getRemoteStream?.();
        const remote = (stream?.getVideoTracks() || []).filter(isPlaying);
        this.state.remote = remote.length > 0;
        this.show(this.remoteRef(), remote);
        this.show(this.localRef(), meeting.getVideoTracks(call));
    }

    /** Show the first of these tracks, or nothing. */
    show(el, [track]) {
        if (!el || el.voicemlTrack === track) {
            return;
        }
        el.voicemlTrack = track;
        el.muted = true;
        el.srcObject = track ? new MediaStream([track]) : null;
        if (track) {
            // A browser that waits for a click shows the first picture
            el.play()?.catch(() => null);
        }
    }
}
