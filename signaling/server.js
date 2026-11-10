// mirrordroid/signaling/server.js
// Production-Ready WebRTC Signaling, Google OIDC Authentication & Device Presence Registry.

const http = require('http');
const fs = require('fs');
const path = require('path');
const crypto = require('crypto');
const { WebSocketServer } = require('ws');
const { OAuth2Client } = require('google-auth-library');

// Load environment variables if .env exists
try {
    const envPath = path.join(__dirname, '.env');
    if (fs.existsSync(envPath) && process.loadEnvFile) {
        process.loadEnvFile(envPath);
    }
} catch (err) {
    console.warn('[Config] Notice: .env file not loaded or not found:', err.message);
}

const PORT = parseInt(process.env.PORT || '8080', 10);
const NODE_ENV = process.env.NODE_ENV || 'development';
const GOOGLE_CLIENT_ID_DESKTOP = process.env.GOOGLE_CLIENT_ID_DESKTOP || '';
const GOOGLE_CLIENT_ID_ANDROID = process.env.GOOGLE_CLIENT_ID_ANDROID || '';
const GOOGLE_CLIENT_ID_WEB = process.env.GOOGLE_CLIENT_ID_WEB || '';
const ALLOWED_AUDIENCES = (process.env.ALLOWED_AUDIENCES || '')
    .split(',')
    .map(s => s.trim())
    .filter(Boolean);

if (GOOGLE_CLIENT_ID_DESKTOP && !ALLOWED_AUDIENCES.includes(GOOGLE_CLIENT_ID_DESKTOP)) ALLOWED_AUDIENCES.push(GOOGLE_CLIENT_ID_DESKTOP);
if (GOOGLE_CLIENT_ID_ANDROID && !ALLOWED_AUDIENCES.includes(GOOGLE_CLIENT_ID_ANDROID)) ALLOWED_AUDIENCES.push(GOOGLE_CLIENT_ID_ANDROID);
if (GOOGLE_CLIENT_ID_WEB && !ALLOWED_AUDIENCES.includes(GOOGLE_CLIENT_ID_WEB)) ALLOWED_AUDIENCES.push(GOOGLE_CLIENT_ID_WEB);

const authClient = ALLOWED_AUDIENCES.length > 0 ? new OAuth2Client() : null;

// TURN / ICE Configuration (RFC 5766 REST API)
const ICE_SERVERS_URLS = (process.env.ICE_SERVERS_URLS || 'stun:stun.l.google.com:19302,stun:stun1.l.google.com:19302')
    .split(',')
    .map(s => s.trim())
    .filter(Boolean);
const TURN_SECRET = process.env.TURN_SECRET || '';
const TURN_TTL_SECONDS = parseInt(process.env.TURN_TTL_SECONDS || '3600', 10);
const SESSION_TTL_SECONDS = parseInt(process.env.SESSION_TTL_SECONDS || '1800', 10);
const DEVICE_HEARTBEAT_TIMEOUT_MS = parseInt(process.env.DEVICE_HEARTBEAT_TIMEOUT_MS || '60000', 10);
const PAIR_REQUEST_TTL_SECONDS = parseInt(process.env.PAIR_REQUEST_TTL_SECONDS || '60', 10);

// In-memory Registries
// devices: deviceId -> { deviceId, userSub, deviceName, ip, lastSeen, capabilities, status }
const devices = new Map();

// pairRequests: requestId -> { requestId, targetDeviceId, userSub, mobileName, status: 'pending'|'approved'|'rejected'|'expired', permission: null|'view'|'control', sessionId: null, createdAt, expiresAt }
const pairRequests = new Map();

// sessions: sessionId -> { sessionId, userSub, desktopDeviceId, mobileName, permission: 'view'|'control', createdAt, expiresAt, senderWs: null, receiverWs: null, status: 'active'|'revoked' }
const sessions = new Map();

// Verification of Google ID Token or Dev Token
async function verifyAuthToken(token) {
    if (!token || typeof token !== 'string') return null;

    // Development mode bypass for automated tests or local development without internet
    if (NODE_ENV === 'development' || ALLOWED_AUDIENCES.length === 0) {
        if (token.startsWith('dev_') || token.startsWith('mock_') || token.startsWith('test_')) {
            const isExplicitSub = token.includes('alpha') || token.includes('beta') || token.includes('other');
            return {
                sub: isExplicitSub ? `dev-user-${token.replace(/[^a-zA-Z0-9_-]/g, '')}` : 'dev-user-shared',
                name: 'Development User',
                email: 'dev@mirrordroid.local',
                isDev: true
            };
        }
    }

    if (!authClient || ALLOWED_AUDIENCES.length === 0) {
        console.warn('[Auth] Rejected token: No Google Client ID configured in non-dev mode.');
        return null;
    }

    try {
        const ticket = await authClient.verifyIdToken({
            idToken: token,
            audience: ALLOWED_AUDIENCES
        });
        const payload = ticket.getPayload();
        if (!payload || !payload.sub) {
            return null;
        }

        // Validate issuer
        const validIssuers = ['accounts.google.com', 'https://accounts.google.com'];
        if (!validIssuers.includes(payload.iss)) {
            console.warn('[Auth] Invalid token issuer:', payload.iss);
            return null;
        }

        // Validate expiry
        const nowSec = Math.floor(Date.now() / 1000);
        if (payload.exp && payload.exp < nowSec) {
            console.warn('[Auth] Token has expired.');
            return null;
        }

        return {
            sub: payload.sub,
            name: payload.name || payload.email || 'Google User',
            email: payload.email || '',
            picture: payload.picture || ''
        };
    } catch (err) {
        console.warn('[Auth] Token verification failed:', err.message);
        return null;
    }
}

// Generate RFC 5766 HMAC-SHA1 short-lived TURN credentials
function generateTurnCredentials(userSub) {
    const stunServers = [];
    const turnServers = [];

    for (const url of ICE_SERVERS_URLS) {
        if (url.startsWith('turn:') || url.startsWith('turns:')) {
            turnServers.push(url);
        } else {
            stunServers.push(url);
        }
    }

    const iceServers = [];
    if (stunServers.length > 0) {
        iceServers.push({ urls: stunServers });
    }

    if (turnServers.length > 0 && TURN_SECRET) {
        const expiryUnix = Math.floor(Date.now() / 1000) + TURN_TTL_SECONDS;
        const username = `${expiryUnix}:${userSub}`;
        const credential = crypto
            .createHmac('sha1', TURN_SECRET)
            .update(username)
            .digest('base64');

        iceServers.push({
            urls: turnServers,
            username,
            credential,
            ttl: TURN_TTL_SECONDS
        });
    }

    return {
        iceServers,
        hasTurn: Boolean(turnServers.length > 0 && TURN_SECRET)
    };
}

// Helper to read JSON request body
function readJsonBody(req) {
    return new Promise((resolve, reject) => {
        let body = '';
        req.on('data', chunk => {
            body += chunk;
            if (body.length > 1024 * 1024) { // 1MB limit
                req.destroy();
                reject(new Error('Payload Too Large'));
            }
        });
        req.on('end', () => {
            try {
                resolve(body ? JSON.parse(body) : {});
            } catch (err) {
                reject(new Error('Invalid JSON format'));
            }
        });
        req.on('error', reject);
    });
}

function sendJson(res, statusCode, data) {
    const jsonStr = JSON.stringify(data);
    res.writeHead(statusCode, {
        'Content-Type': 'application/json',
        'Content-Length': Buffer.byteLength(jsonStr),
        'Access-Control-Allow-Origin': '*',
        'Access-Control-Allow-Methods': 'GET, POST, DELETE, OPTIONS',
        'Access-Control-Allow-Headers': 'Content-Type, Authorization'
    });
    res.end(jsonStr);
}

// Extract Bearer token from Authorization header or body
async function extractUser(req, body = null) {
    let token = null;
    const authHeader = req.headers['authorization'];
    if (authHeader && authHeader.startsWith('Bearer ')) {
        token = authHeader.substring(7).trim();
    } else if (body && body.token) {
        token = body.token;
    }
    if (!token) return null;
    return await verifyAuthToken(token);
}

// Periodic cleanup of stale devices, pair requests, and sessions
setInterval(() => {
    const now = Date.now();

    // Expire devices with no heartbeat
    for (const [id, dev] of devices.entries()) {
        if (now - dev.lastSeen > DEVICE_HEARTBEAT_TIMEOUT_MS) {
            dev.status = 'offline';
        }
    }

    // Expire pending pair requests
    for (const [id, req] of pairRequests.entries()) {
        if (req.status === 'pending' && now > req.expiresAt) {
            req.status = 'expired';
        }
    }

    // Expire active sessions
    for (const [id, sess] of sessions.entries()) {
        if (now > sess.expiresAt && sess.status === 'active') {
            sess.status = 'expired';
            if (sess.senderWs && sess.senderWs.readyState === sess.senderWs.OPEN) {
                sess.senderWs.send(JSON.stringify({ type: 'session_terminated', reason: 'expired' }));
                sess.senderWs.close();
            }
            if (sess.receiverWs && sess.receiverWs.readyState === sess.receiverWs.OPEN) {
                sess.receiverWs.send(JSON.stringify({ type: 'session_terminated', reason: 'expired' }));
                sess.receiverWs.close();
            }
        }
    }
}, 10000);

// HTTP REST Server & Mobile Web Client Gateway
const server = http.createServer(async (req, res) => {
    // CORS preflight
    if (req.method === 'OPTIONS') {
        res.writeHead(204, {
            'Access-Control-Allow-Origin': '*',
            'Access-Control-Allow-Methods': 'GET, POST, DELETE, OPTIONS',
            'Access-Control-Allow-Headers': 'Content-Type, Authorization'
        });
        res.end();
        return;
    }

    const parsedUrl = new URL(req.url, `http://${req.headers.host || 'localhost'}`);
    const pathname = parsedUrl.pathname;

    try {
        // --- REST API Endpoints ---

        // Health check & Server Status
        if (req.method === 'GET' && pathname === '/v1/status') {
            sendJson(res, 200, {
                status: 'online',
                service: 'MirrorDroid Signaling & Auth Gateway',
                environment: NODE_ENV,
                googleClientId: GOOGLE_CLIENT_ID_WEB || GOOGLE_CLIENT_ID_DESKTOP || '',
                turnRelaySupported: Boolean(TURN_SECRET),
                activeSessionsCount: Array.from(sessions.values()).filter(s => s.status === 'active').length,
                onlineDevicesCount: Array.from(devices.values()).filter(d => d.status === 'online').length
            });
            return;
        }

        // Verify Token & Create Auth Session
        if (req.method === 'POST' && pathname === '/v1/auth/session') {
            const body = await readJsonBody(req);
            const user = await verifyAuthToken(body.token);
            if (!user) {
                sendJson(res, 401, { error: 'Invalid or expired Google ID token' });
                return;
            }
            sendJson(res, 200, {
                status: 'authenticated',
                user: {
                    sub: user.sub,
                    name: user.name,
                    email: user.email,
                    isDev: Boolean(user.isDev)
                }
            });
            return;
        }

        // Register / Update Device Presence (Desktop)
        if (req.method === 'POST' && pathname === '/v1/devices') {
            const body = await readJsonBody(req);
            const user = await extractUser(req, body);
            if (!user) {
                sendJson(res, 401, { error: 'Authentication required' });
                return;
            }

            const deviceId = body.deviceId || crypto.randomUUID();
            const deviceName = body.deviceName || 'MirrorDroid Desktop';
            const capabilities = body.capabilities || ['screen_share', 'remote_control'];

            const record = {
                deviceId,
                userSub: user.sub,
                deviceName,
                capabilities,
                ip: req.socket.remoteAddress,
                lastSeen: Date.now(),
                status: 'online'
            };
            devices.set(deviceId, record);

            sendJson(res, 200, { status: 'registered', device: record });
            return;
        }

        // Device Heartbeat Keepalive
        if (req.method === 'POST' && pathname.startsWith('/v1/devices/') && pathname.endsWith('/heartbeat')) {
            const parts = pathname.split('/');
            const deviceId = parts[3];
            const body = await readJsonBody(req);
            const user = await extractUser(req, body);
            if (!user) {
                sendJson(res, 401, { error: 'Authentication required' });
                return;
            }

            const dev = devices.get(deviceId);
            if (!dev || dev.userSub !== user.sub) {
                sendJson(res, 404, { error: 'Device not found or not owned by user' });
                return;
            }

            dev.lastSeen = Date.now();
            dev.status = 'online';
            sendJson(res, 200, { status: 'alive', deviceId, lastSeen: dev.lastSeen });
            return;
        }

        // List Online Devices for User (for Mobile client picker)
        if (req.method === 'GET' && pathname === '/v1/devices') {
            const user = await extractUser(req);
            if (!user) {
                sendJson(res, 401, { error: 'Authentication required' });
                return;
            }

            const now = Date.now();
            const userDevices = [];
            for (const dev of devices.values()) {
                if (dev.userSub === user.sub && (now - dev.lastSeen <= DEVICE_HEARTBEAT_TIMEOUT_MS)) {
                    userDevices.push({
                        deviceId: dev.deviceId,
                        deviceName: dev.deviceName,
                        capabilities: dev.capabilities,
                        lastSeen: dev.lastSeen,
                        status: 'online'
                    });
                }
            }

            sendJson(res, 200, { devices: userDevices });
            return;
        }

        // Create Pair Request (Initiated by Mobile Receiver)
        if (req.method === 'POST' && pathname === '/v1/pair-requests') {
            const body = await readJsonBody(req);
            const user = await extractUser(req, body);
            if (!user) {
                sendJson(res, 401, { error: 'Authentication required' });
                return;
            }

            const targetDeviceId = body.targetDeviceId;
            if (!targetDeviceId || !devices.has(targetDeviceId)) {
                sendJson(res, 404, { error: 'Target desktop device not found or offline' });
                return;
            }

            const targetDev = devices.get(targetDeviceId);
            if (targetDev.userSub !== user.sub) {
                sendJson(res, 403, { error: 'Access denied: Target device belongs to a different Google account' });
                return;
            }

            const requestId = crypto.randomUUID();
            const pairReq = {
                requestId,
                targetDeviceId,
                userSub: user.sub,
                mobileName: body.mobileName || 'Android Device',
                status: 'pending',
                permission: null,
                sessionId: null,
                createdAt: Date.now(),
                expiresAt: Date.now() + (PAIR_REQUEST_TTL_SECONDS * 1000)
            };
            pairRequests.set(requestId, pairReq);

            sendJson(res, 201, {
                status: 'pending',
                requestId,
                expiresInSeconds: PAIR_REQUEST_TTL_SECONDS
            });
            return;
        }

        // Get Pending Pair Requests for Desktop Device
        if (req.method === 'GET' && pathname === '/v1/pair-requests/pending') {
            const user = await extractUser(req);
            if (!user) {
                sendJson(res, 401, { error: 'Authentication required' });
                return;
            }

            const targetDeviceId = parsedUrl.searchParams.get('deviceId');
            const now = Date.now();
            const pendingList = [];

            for (const preq of pairRequests.values()) {
                if (preq.userSub === user.sub &&
                    preq.status === 'pending' &&
                    now <= preq.expiresAt &&
                    (!targetDeviceId || preq.targetDeviceId === targetDeviceId)) {
                    pendingList.push({
                        requestId: preq.requestId,
                        targetDeviceId: preq.targetDeviceId,
                        mobileName: preq.mobileName,
                        createdAt: preq.createdAt,
                        expiresAt: preq.expiresAt
                    });
                }
            }

            sendJson(res, 200, { requests: pendingList });
            return;
        }

        // Check Status of a Pair Request (Mobile Polling or Checking)
        if (req.method === 'GET' && pathname.startsWith('/v1/pair-requests/') && !pathname.endsWith('/decision')) {
            const requestId = pathname.split('/')[3];
            const preq = pairRequests.get(requestId);
            if (!preq) {
                sendJson(res, 404, { error: 'Pair request not found' });
                return;
            }

            if (preq.status === 'pending' && Date.now() > preq.expiresAt) {
                preq.status = 'expired';
            }

            sendJson(res, 200, {
                requestId: preq.requestId,
                status: preq.status,
                permission: preq.permission,
                sessionId: preq.sessionId
            });
            return;
        }

        // Desktop Decision on Pair Request (Approve: 'view'|'control' or Reject)
        if (req.method === 'POST' && pathname.startsWith('/v1/pair-requests/') && pathname.endsWith('/decision')) {
            const requestId = pathname.split('/')[3];
            const body = await readJsonBody(req);
            const user = await extractUser(req, body);
            if (!user) {
                sendJson(res, 401, { error: 'Authentication required' });
                return;
            }

            const preq = pairRequests.get(requestId);
            if (!preq || preq.userSub !== user.sub) {
                sendJson(res, 404, { error: 'Pair request not found or unauthorized' });
                return;
            }

            if (Date.now() > preq.expiresAt || preq.status !== 'pending') {
                sendJson(res, 400, { error: `Request cannot be decided (current status: ${preq.status})` });
                return;
            }

            const decision = body.action; // 'approve' | 'reject'
            if (decision === 'approve') {
                const permission = body.permission === 'control' ? 'control' : 'view';
                const sessionId = crypto.randomUUID();
                const sessionRecord = {
                    sessionId,
                    userSub: user.sub,
                    desktopDeviceId: preq.targetDeviceId,
                    mobileName: preq.mobileName,
                    permission,
                    createdAt: Date.now(),
                    expiresAt: Date.now() + (SESSION_TTL_SECONDS * 1000),
                    senderWs: null,
                    receiverWs: null,
                    status: 'active'
                };
                sessions.set(sessionId, sessionRecord);

                preq.status = 'approved';
                preq.permission = permission;
                preq.sessionId = sessionId;

                sendJson(res, 200, {
                    status: 'approved',
                    sessionId,
                    permission,
                    expiresAt: sessionRecord.expiresAt
                });
            } else {
                preq.status = 'rejected';
                sendJson(res, 200, { status: 'rejected' });
            }
            return;
        }

        // Ephemeral TURN Credentials for Authorized Session
        if (req.method === 'POST' && pathname.startsWith('/v1/sessions/') && pathname.endsWith('/turn-credentials')) {
            const sessionId = pathname.split('/')[3];
            const body = await readJsonBody(req);
            const user = await extractUser(req, body);
            if (!user) {
                sendJson(res, 401, { error: 'Authentication required' });
                return;
            }

            const sess = sessions.get(sessionId);
            if (!sess || sess.userSub !== user.sub || sess.status !== 'active') {
                sendJson(res, 403, { error: 'Session not active or unauthorized' });
                return;
            }

            const creds = generateTurnCredentials(user.sub);
            sendJson(res, 200, {
                sessionId,
                iceServers: creds.iceServers,
                relaySupported: creds.hasTurn
            });
            return;
        }

        // Terminate / Revoke Active Session
        if (req.method === 'DELETE' && pathname.startsWith('/v1/sessions/')) {
            const sessionId = pathname.split('/')[3];
            const body = await readJsonBody(req);
            const user = await extractUser(req, body);
            if (!user) {
                sendJson(res, 401, { error: 'Authentication required' });
                return;
            }

            const sess = sessions.get(sessionId);
            if (!sess || sess.userSub !== user.sub) {
                sendJson(res, 404, { error: 'Session not found' });
                return;
            }

            sess.status = 'revoked';
            if (sess.senderWs && sess.senderWs.readyState === sess.senderWs.OPEN) {
                sess.senderWs.send(JSON.stringify({ type: 'session_terminated', reason: 'revoked' }));
                sess.senderWs.close(1000, 'Session revoked');
            }
            if (sess.receiverWs && sess.receiverWs.readyState === sess.receiverWs.OPEN) {
                sess.receiverWs.send(JSON.stringify({ type: 'session_terminated', reason: 'revoked' }));
                sess.receiverWs.close(1000, 'Session revoked');
            }

            sendJson(res, 200, { status: 'revoked', sessionId });
            return;
        }

        // --- Static Web Client Fallback (public/) ---
        let filePath = path.join(__dirname, 'public', pathname === '/' ? 'index.html' : pathname);
        if (!fs.existsSync(filePath)) {
            filePath = path.join(__dirname, 'public', 'index.html');
        }

        if (fs.existsSync(filePath)) {
            const ext = path.extname(filePath).toLowerCase();
            const mimeTypes = {
                '.html': 'text/html; charset=utf-8',
                '.js': 'application/javascript',
                '.css': 'text/css',
                '.json': 'application/json',
                '.png': 'image/png',
                '.svg': 'image/svg+xml',
                '.ico': 'image/x-icon'
            };
            const contentType = mimeTypes[ext] || 'application/octet-stream';
            fs.readFile(filePath, (err, content) => {
                if (err) {
                    res.writeHead(500);
                    res.end('Internal Server Error');
                    return;
                }
                res.writeHead(200, { 'Content-Type': contentType });
                res.end(content);
            });
            return;
        }

        sendJson(res, 404, { error: 'Not Found' });
    } catch (err) {
        console.error('[Signaling Server HTTP Error]', err);
        sendJson(res, 500, { error: err.message || 'Internal Server Error' });
    }
});

// --- WebSocket Signaling Server (/v1/signaling) ---
const wss = new WebSocketServer({ server });

wss.on('connection', (ws, req) => {
    let authenticatedSession = null;
    let peerRole = null; // 'sender' | 'receiver'

    // Connection timeout for auth message: client must authenticate within 10s
    const authTimeout = setTimeout(() => {
        if (!authenticatedSession) {
            ws.close(4001, 'Authentication Timeout: Auth message not received');
        }
    }, 10000);

    ws.on('message', async (message, isBinary) => {
        // Strict PRD rule: Never relay binary video chunks through signaling!
        if (isBinary) {
            console.warn('[Signaling] Blocked binary payload: Video relay via signaling is prohibited.');
            return;
        }

        let data;
        try {
            data = JSON.parse(message.toString('utf8'));
        } catch (e) {
            console.warn('[Signaling] Invalid JSON received from client.');
            return;
        }

        // 1. Initial Handshake / Auth Message
        if (data.type === 'auth') {
            const { sessionId, token, role } = data;
            if (!sessionId || !token || (role !== 'sender' && role !== 'receiver')) {
                ws.send(JSON.stringify({ type: 'auth_error', message: 'Missing sessionId, role, or token' }));
                ws.close(4003, 'Invalid auth payload');
                return;
            }

            const user = await verifyAuthToken(token);
            if (!user) {
                ws.send(JSON.stringify({ type: 'auth_error', message: 'Token authentication failed' }));
                ws.close(4001, 'Authentication failed');
                return;
            }

            const sess = sessions.get(sessionId);
            if (!sess || sess.status !== 'active') {
                ws.send(JSON.stringify({ type: 'auth_error', message: 'Session does not exist or has expired' }));
                ws.close(4004, 'Session inactive');
                return;
            }

            if (sess.userSub !== user.sub) {
                ws.send(JSON.stringify({ type: 'auth_error', message: 'Unauthorized session access' }));
                ws.close(4003, 'Session user mismatch');
                return;
            }

            clearTimeout(authTimeout);
            authenticatedSession = sess;
            peerRole = role;

            if (role === 'sender') {
                sess.senderWs = ws;
            } else {
                sess.receiverWs = ws;
            }

            console.log(`[Signaling] Session "${sessionId}" authenticated for role "${role}" (${user.name || user.email}).`);

            const counterpart = role === 'sender' ? sess.receiverWs : sess.senderWs;
            ws.send(JSON.stringify({
                type: 'auth_success',
                sessionId,
                role,
                permission: sess.permission,
                counterpartReady: Boolean(counterpart && counterpart.readyState === ws.OPEN)
            }));

            if (counterpart && counterpart.readyState === ws.OPEN) {
                counterpart.send(JSON.stringify({
                    type: 'peer_ready',
                    role,
                    sessionId
                }));
            }
            return;
        }

        // 2. All other signaling messages require authenticated session
        if (!authenticatedSession || authenticatedSession.status !== 'active') {
            ws.send(JSON.stringify({ type: 'error', message: 'Unauthenticated signaling attempt' }));
            return;
        }

        const sess = authenticatedSession;
        const counterpart = peerRole === 'sender' ? sess.receiverWs : sess.senderWs;

        // Supported signaling actions: offer, answer, candidate, ice_restart, permission_update
        const allowedTypes = ['offer', 'answer', 'candidate', 'ice_restart', 'permission_update', 'ping'];
        if (!allowedTypes.includes(data.type)) {
            console.warn(`[Signaling] Ignored unsupported message type: ${data.type}`);
            return;
        }

        if (data.type === 'ping') {
            ws.send(JSON.stringify({ type: 'pong' }));
            return;
        }

        // Relay only to the counterpart peer within the same session
        if (counterpart && counterpart.readyState === ws.OPEN) {
            counterpart.send(JSON.stringify({
                ...data,
                from: peerRole,
                sessionId: sess.sessionId
            }));
        }
    });

    ws.on('close', () => {
        clearTimeout(authTimeout);
        if (authenticatedSession && peerRole) {
            console.log(`[Signaling] Session "${authenticatedSession.sessionId}" peer "${peerRole}" disconnected.`);
            if (peerRole === 'sender' && authenticatedSession.senderWs === ws) {
                authenticatedSession.senderWs = null;
            } else if (peerRole === 'receiver' && authenticatedSession.receiverWs === ws) {
                authenticatedSession.receiverWs = null;
            }

            const counterpart = peerRole === 'sender' ? authenticatedSession.receiverWs : authenticatedSession.senderWs;
            if (counterpart && counterpart.readyState === ws.OPEN) {
                counterpart.send(JSON.stringify({
                    type: 'peer_disconnected',
                    role: peerRole,
                    sessionId: authenticatedSession.sessionId
                }));
            }
        }
    });

    ws.on('error', (err) => {
        console.warn(`[Signaling] Peer socket error (${peerRole || 'unauth'}):`, err.message);
    });
});

if (require.main === module) {
    server.listen(PORT, '0.0.0.0', () => {
        console.log(`=======================================================`);
        console.log(` MirrorDroid WebRTC Signaling & Auth Server Active!`);
        console.log(` Port:         ${PORT}`);
        console.log(` Environment:  ${NODE_ENV}`);
        console.log(` Auth:         Google OIDC (${ALLOWED_AUDIENCES.length} Audiences Configured)`);
        console.log(` TURN Relay:   ${TURN_SECRET ? 'RFC 5766 Enabled' : 'STUN Only (No TURN Secret)'}`);
        console.log(` HTTP & API:   http://localhost:${PORT}/v1/status`);
        console.log(` WebSocket:    ws://localhost:${PORT}/v1/signaling`);
        console.log(`=======================================================`);
    });
}

module.exports = { server, wss, devices, pairRequests, sessions, verifyAuthToken, generateTurnCredentials };
