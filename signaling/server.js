// mirrordroid/signaling/server.js
// High-performance WebSocket Signaling Server & Mobile Web PWA Gateway for MirrorDroid.

const http = require('http');
const fs = require('fs');
const path = require('path');
const { WebSocketServer } = require('ws');
const { OAuth2Client } = require('google-auth-library');

const PORT = process.env.PORT || 8080;
const GOOGLE_CLIENT_ID = process.env.GOOGLE_CLIENT_ID || "";
const authClient = GOOGLE_CLIENT_ID ? new OAuth2Client(GOOGLE_CLIENT_ID) : null;

// Static file server for mobile web client
const server = http.createServer((req, res) => {
    let filePath = path.join(__dirname, 'public', req.url === '/' ? 'index.html' : req.url);
    if (!fs.existsSync(filePath)) {
        filePath = path.join(__dirname, 'public', 'index.html');
    }
    const ext = path.extname(filePath).toLowerCase();
    const mimeTypes = {
        '.html': 'text/html; charset=utf-8',
        '.js': 'application/javascript',
        '.css': 'text/css',
        '.json': 'application/json',
        '.png': 'image/png',
        '.svg': 'image/svg+xml'
    };
    const contentType = mimeTypes[ext] || 'application/octet-stream';

    fs.readFile(filePath, (err, content) => {
        if (err) {
            res.writeHead(500);
            res.end("Internal Server Error");
            return;
        }
        res.writeHead(200, { 'Content-Type': contentType });
        res.end(content);
    });
});

const wss = new WebSocketServer({ server });
const rooms = new Map(); // roomId -> { sender: ws, receiver: ws, createdAt: number }

async function authenticateToken(token) {
    if (!token) return { uid: "lan_guest", name: "LAN Guest", email: "guest@lan.local" };
    if (token.startsWith("dev_") || token.startsWith("mock_")) {
        return { uid: token, name: "Developer Mode", email: "dev@local.host" };
    }
    if (authClient) {
        try {
            const ticket = await authClient.verifyIdToken({
                idToken: token,
                audience: GOOGLE_CLIENT_ID,
            });
            const payload = ticket.getPayload();
            return { uid: payload.sub, name: payload.name, email: payload.email };
        } catch (e) {
            console.warn("[Signaling] Google token validation error:", e.message);
            return null;
        }
    }
    // Default fallback for LAN mode
    return { uid: token, name: "LAN User", email: `${token}@lan.local` };
}

wss.on('connection', async (ws, req) => {
    const url = new URL(req.url, `http://${req.headers.host}`);
    const token = url.searchParams.get("token") || "default_room";
    const role = url.searchParams.get("role") || "receiver"; // "sender" or "receiver"
    const requestedRoom = url.searchParams.get("room");

    const auth = await authenticateToken(token);
    if (!auth) {
        ws.close(4001, "Google Authentication Failed");
        return;
    }

    const roomId = requestedRoom || auth.uid;

    if (!rooms.has(roomId)) {
        rooms.set(roomId, { sender: null, receiver: null, createdAt: Date.now() });
    }
    const room = rooms.get(roomId);
    room[role] = ws;

    console.log(`[Signaling] Room "${roomId}" - ${role.toUpperCase()} connected (${auth.name || auth.email}).`);

    // Notify peer if counterpart is already waiting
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
        } catch (err) {
            console.error("[Signaling] Invalid JSON payload:", err.message);
        }
    });

    ws.on('close', () => {
        console.log(`[Signaling] Room "${roomId}" - ${role.toUpperCase()} disconnected.`);
        if (room[role] === ws) {
            room[role] = null;
        }
        const remaining = role === 'sender' ? room.receiver : room.sender;
        if (remaining && remaining.readyState === ws.OPEN) {
            remaining.send(JSON.stringify({ type: 'peer_disconnected', role }));
        }
        if (!room.sender && !room.receiver) {
            rooms.delete(roomId);
        }
    });
});

server.listen(PORT, '0.0.0.0', () => {
    console.log(`=======================================================`);
    console.log(` MirrorDroid WebRTC Signaling & Web Gateway Active!`);
    console.log(` HTTP & PWA:  http://localhost:${PORT}`);
    console.log(` WebSocket:   ws://localhost:${PORT}`);
    console.log(` Local LAN:   http://<LAPTOP_LOCAL_IP>:${PORT}`);
    console.log(`=======================================================`);
});

