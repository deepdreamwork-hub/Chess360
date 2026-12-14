import { Chessground } from "./vendor/chessground/dist/chessground.min.js";

const boardElement = document.getElementById("board");
let ground;

function sendMessage(type, fields = {}) {
  window.parent.postMessage(
    { isStreamlitMessage: true, type, ...fields },
    "*",
  );
}

function render(args) {
  const config = {
    fen: args.fen,
    orientation: args.orientation,
    turnColor: args.turnColor,
    coordinates: true,
    lastMove: args.lastMove ?? [],
    check: args.check ? args.turnColor : false,
    highlight: { lastMove: true, check: true },
    animation: { enabled: true, duration: 180 },
    movable: {
      free: false,
      color: args.turnColor,
      dests: new Map(Object.entries(args.dests)),
      showDests: true,
      events: {
        after: (from, to) => {
          sendMessage("streamlit:setComponentValue", {
            dataType: "json",
            value: {
              from,
              to,
              id: `${Date.now()}-${Math.random()}`,
            },
          });
        },
      },
    },
    draggable: { enabled: true, showGhost: true },
    selectable: { enabled: true },
    premovable: { enabled: false },
    drawable: { enabled: false },
  };

  if (ground) {
    ground.set(config);
  } else {
    ground = Chessground(boardElement, config);
  }
  sendMessage("streamlit:setFrameHeight", {
    height: Math.ceil(document.documentElement.scrollHeight),
  });
}

window.addEventListener("message", event => {
  if (event.data?.type === "streamlit:render") {
    render(event.data.args);
  }
});

new ResizeObserver(() => {
  sendMessage("streamlit:setFrameHeight", {
    height: Math.ceil(document.documentElement.scrollHeight),
  });
}).observe(document.documentElement);

sendMessage("streamlit:componentReady", { apiVersion: 1 });
