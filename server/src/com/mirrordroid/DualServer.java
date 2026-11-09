// server/src/com/mirrordroid/DualServer.java
// Dual-mode server listener: accepts connections concurrently via either
// Android LocalServerSocket (for ADB port forwarding over USB) or direct
// TCP ServerSocket on 0.0.0.0 (for ultra-low-latency direct LAN / Wi-Fi streaming).

package com.mirrordroid;

import android.net.LocalServerSocket;
import android.net.LocalSocket;

import java.io.IOException;
import java.io.InputStream;
import java.io.OutputStream;
import java.net.ServerSocket;
import java.net.Socket;
import java.util.concurrent.ArrayBlockingQueue;
import java.util.concurrent.BlockingQueue;
import java.util.concurrent.atomic.AtomicBoolean;

public class DualServer {
    private LocalServerSocket localServer;
    private ServerSocket tcpServer;
    private final BlockingQueue<StreamConnection> queue;
    private final AtomicBoolean accepted = new AtomicBoolean(false);
    private final boolean recurring;
    private volatile boolean closed = false;

    public DualServer(String socketName, int tcpPort) throws IOException {
        this(socketName, tcpPort, false);
    }

    public DualServer(String socketName, int tcpPort, boolean recurring) throws IOException {
        this.recurring = recurring;
        this.queue = new ArrayBlockingQueue<>(8);

        LocalServerSocket ls = null;
        ServerSocket ts = null;

        // Try to bind listeners with retries in case old server process is still releasing sockets
        for (int retry = 0; retry < 10; retry++) {
            if (ls == null) {
                try {
                    ls = new LocalServerSocket(socketName);
                } catch (IOException e) {
                    if (retry < 9 && e.getMessage() != null && e.getMessage().contains("Address already in use")) {
                        // socket still occupied by dying process, will retry
                    } else if (retry == 9) {
                        System.out.println("[MirrorDroid] Local socket " + socketName + " note: " + e.getMessage());
                    }
                }
            }

            if (ts == null && tcpPort > 0) {
                try {
                    ts = new ServerSocket();
                    ts.setReuseAddress(true);
                    ts.bind(new java.net.InetSocketAddress(tcpPort));
                } catch (Throwable t) {
                    ts = null;
                }
            }

            if (ls != null && (ts != null || tcpPort <= 0)) {
                break; // Both listeners ready!
            }

            if (retry >= 3 && (ls != null || ts != null)) {
                break; // At least one is ready after waiting
            }

            try { Thread.sleep(400); } catch (InterruptedException ignored) {}
        }

        this.localServer = ls;
        this.tcpServer = ts;

        if (this.localServer != null) {
            System.out.println("[MirrorDroid] Local abstract socket listening: " + socketName);
        }
        if (this.tcpServer != null) {
            System.out.println("[MirrorDroid] Direct LAN TCP socket listening on port: " + tcpPort);
        }

        if (this.localServer == null && this.tcpServer == null) {
            throw new IOException("Both LocalSocket and TCP ServerSocket failed to bind for " + socketName);
        }

        // Start listening concurrently on available listeners
        if (this.localServer != null) {
            Thread localThread = new Thread(this::listenLocal, "local-accept-" + socketName);
            localThread.setDaemon(true);
            localThread.start();
        }

        if (this.tcpServer != null) {
            Thread tcpThread = new Thread(this::listenTcp, "tcp-accept-" + tcpPort);
            tcpThread.setDaemon(true);
            tcpThread.start();
        }
    }

    private void listenLocal() {
        while (!closed) {
            if (localServer == null) break;
            try {
                LocalSocket sock = localServer.accept();
                System.out.println("[MirrorDroid] Client connected via LocalSocket (ADB forward).");
                queue.offer(new LocalSocketConnection(sock));
                if (!recurring) {
                    break;
                }
            } catch (Exception ignored) {
                break;
            }
        }
    }

    private void listenTcp() {
        while (!closed) {
            if (tcpServer == null) break;
            try {
                Socket sock = tcpServer.accept();
                System.out.println("[MirrorDroid] Client connected via Direct LAN TCP (Zero-Lag Mode)!");
                try {
                    sock.setTcpNoDelay(true);
                    sock.setSendBufferSize(64 * 1024);
                    sock.setReceiveBufferSize(64 * 1024);
                } catch (Exception ignored) {}
                queue.offer(new TcpSocketConnection(sock));
                if (!recurring) {
                    break;
                }
            } catch (Exception ignored) {
                break;
            }
        }
    }

    public StreamConnection accept() throws InterruptedException {
        return queue.take();
    }

    public StreamConnection accept(long timeoutMs) throws InterruptedException {
        return queue.poll(timeoutMs, java.util.concurrent.TimeUnit.MILLISECONDS);
    }

    private void closeUnusedTcp() {
        if (tcpServer != null) {
            try { tcpServer.close(); } catch (Exception ignored) {}
            tcpServer = null;
        }
    }

    private void closeUnusedLocal() {
        if (localServer != null) {
            try { localServer.close(); } catch (Exception ignored) {}
            localServer = null;
        }
    }

    public void close() {
        closed = true;
        closeUnusedTcp();
        closeUnusedLocal();
    }

    public static class LocalSocketConnection implements StreamConnection {
        private final LocalSocket socket;

        public LocalSocketConnection(LocalSocket socket) {
            this.socket = socket;
        }

        @Override
        public InputStream getInputStream() throws IOException {
            return socket.getInputStream();
        }

        @Override
        public OutputStream getOutputStream() throws IOException {
            return socket.getOutputStream();
        }

        @Override
        public void close() throws IOException {
            socket.close();
        }
    }

    public static class TcpSocketConnection implements StreamConnection {
        private final Socket socket;

        public TcpSocketConnection(Socket socket) {
            this.socket = socket;
        }

        @Override
        public InputStream getInputStream() throws IOException {
            return socket.getInputStream();
        }

        @Override
        public OutputStream getOutputStream() throws IOException {
            return socket.getOutputStream();
        }

        @Override
        public void close() throws IOException {
            socket.close();
        }
    }
}

