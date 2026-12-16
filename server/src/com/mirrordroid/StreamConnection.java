// server/src/com/mirrordroid/StreamConnection.java
// Universal stream socket abstraction supporting both Android LocalSocket (UNIX domain)
// and standard Java TCP Socket (Direct Wi-Fi / LAN).

package com.mirrordroid;

import java.io.Closeable;
import java.io.IOException;
import java.io.InputStream;
import java.io.OutputStream;

public interface StreamConnection extends Closeable {
    InputStream getInputStream() throws IOException;
    OutputStream getOutputStream() throws IOException;
    @Override
    void close() throws IOException;
}

