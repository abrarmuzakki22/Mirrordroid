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
        this.queue = new ArrayBlockingQueue<>(recurring ? 8 : 1);
        // 1. Try to create LocalServerSocket with retries if address is busy from recent disconnect
        LocalServerSocket ls = null;
        for (int retry = 0; retry < 3; retry++) {
            try {
                ls = new LocalServerSocket(socketName);
                break;
            } catch (IOException e) {
                if (retry < 2 && e.getMessage() != null && e.getMessage().contains("Address already in use")) {
                    System.out.println("[MirrorDroid] Local socket " + socketName + " busy, waiting for old server to release...");
                    try { Thread.sleep(400); } catch (InterruptedException ignored) {}
                } else {
                    System.out.println("[MirrorDroid] Local socket " + socketName + " note: " + e.getMessage());
                }
            }
        }
        this.localServer = ls;
        if (this.localServer != null) {
            System.out.println("[MirrorDroid] Local abstract socket listening: " + socketName);
        }

        // 2. Open direct TCP ServerSocket with SO_REUSEADDR set BEFORE bind
        if (tcpPort > 0) {
            try {
                this.tcpServer = new ServerSocket();
                this.tcpServer.setReuseAddress(true);
                this.tcpServer.bind(new java.net.InetSocketAddress(tcpPort));
                System.out.println("[MirrorDroid] Direct LAN TCP socket listening on port: " + tcpPort);
            } catch (Throwable t) {
                System.out.println("[MirrorDroid] Notice: Direct TCP port " + tcpPort + " unavailable (" + t.getMessage() + ")");
                this.tcpServer = null;
            }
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
                if (recurring) {
                    queue.offer(new LocalSocketConnection(sock));
                } else if (accepted.compareAndSet(false, true)) {
                    System.out.println("[MirrorDroid] Client connected via LocalSocket (ADB forward).");
                    queue.offer(new LocalSocketConnection(sock));
                    closeUnusedTcp();
                    break;
                } else {
                    try { sock.close(); } catch (Exception ignored) {}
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
                if (recurring) {
                    try {
                        sock.setTcpNoDelay(true);
                        sock.setSendBufferSize(512 * 1024);
                        sock.setReceiveBufferSize(512 * 1024);
                    } catch (Exception ignored) {}
                    queue.offer(new TcpSocketConnection(sock));
                } else if (accepted.compareAndSet(false, true)) {
                    System.out.println("[MirrorDroid] Client connected via Direct LAN TCP (Zero-Lag Mode)!");
                    try {
                        sock.setTcpNoDelay(true);
                        sock.setSendBufferSize(512 * 1024);
                        sock.setReceiveBufferSize(512 * 1024);
                    } catch (Exception ignored) {}
                    queue.offer(new TcpSocketConnection(sock));
                    closeUnusedLocal();
                    break;
                } else {
                    try { sock.close(); } catch (Exception ignored) {}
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

