// cloud_free_server/server.js
// Ultra-lightweight WebRTC Signaling Server for MirrorDroid.
// Designed for 1-click zero-cost deployment on Render / Glitch / Railway / Vercel.
// Memory-only volatile session mapping: 0 MB disk footprint.

const http = require('http');
const { WebSocketServer } = require('ws');

const PORT = process.env.PORT || 8080;

const server = http.createServer((req, res) => {
    res.writeHead(200, { 'Content-Type': 'application/json' });
    res.end(JSON.stringify({
        status: "online",
        service: "MirrorDroid Free Cloud Signaling Relay",
        version: "1.0.0",
        activeRooms: rooms.size,
        timestamp: new Date().toISOString()
    }));
});

const wss = new WebSocketServer({ server });
const rooms = new Map(); // roomId -> { sender: ws, receiver: ws }

wss.on('connection', (ws, req) => {
    const url = new URL(req.url, `http://${req.headers.host || 'localhost'}`);
    const roomId = url.searchParams.get("room") || "mirrordroid_default";
    const role = url.searchParams.get("role") || "receiver"; // "sender" or "receiver"

    if (!rooms.has(roomId)) {
        rooms.set(roomId, { sender: null, receiver: null });
    }
    const room = rooms.get(roomId);
    room[role] = ws;

    console.log(`[Cloud] Room "${roomId}": ${role.toUpperCase()} connected.`);

    const counterpart = role === 'sender' ? room.receiver : room.sender;
    ws.send(JSON.stringify({
        type: 'room_joined',
        role,
        roomId,
        counterpartReady: Boolean(counterpart && counterpart.readyState === ws.OPEN)
    }));

    if (counterpart && counterpart.readyState === ws.OPEN) {
        counterpart.send(JSON.stringify({
            type: 'peer_ready',
            role,
            roomId
        }));
    }

    ws.on('message', (message) => {
        try {
            const data = JSON.parse(message);
            const target = role === 'sender' ? room.receiver : room.sender;
            if (target && target.readyState === ws.OPEN) {
                target.send(JSON.stringify({ ...data, from: role }));
            }
        } catch (e) {
            console.error("[Cloud] Error relaying message:", e.message);
        }
    });

    ws.on('close', () => {
        console.log(`[Cloud] Room "${roomId}": ${role.toUpperCase()} disconnected.`);
        if (room[role] === ws) room[role] = null;
        const counterpart = role === 'sender' ? room.receiver : room.sender;
        if (counterpart && counterpart.readyState === ws.OPEN) {
            counterpart.send(JSON.stringify({ type: 'peer_disconnected', role }));
        }
        if (!room.sender && !room.receiver) {
            rooms.delete(roomId);
        }
    });
});

server.listen(PORT, '0.0.0.0', () => {
    console.log(`MirrorDroid Cloud Relay listening on port ${PORT}`);
});

