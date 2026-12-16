import com.android.apksig.ApkSigner;
import com.android.apksig.ApkVerifier;

import java.io.File;
import java.io.FileInputStream;
import java.security.KeyStore;
import java.security.PrivateKey;
import java.security.cert.Certificate;
import java.security.cert.X509Certificate;
import java.util.ArrayList;
import java.util.Collections;
import java.util.List;

public class ApkSignerTool {
    public static void main(String[] args) throws Exception {
        if (args.length < 5) {
            System.err.println("Usage: ApkSignerTool <input.apk> <output.apk> <keystore.p12> <storePass> <alias>");
            System.exit(1);
        }
        File inputApk = new File(args[0]);
        File outputApk = new File(args[1]);
        File ksFile = new File(args[2]);
        char[] pass = args[3].toCharArray();
        String alias = args[4];

        KeyStore ks = KeyStore.getInstance(ksFile, pass);

        PrivateKey privateKey = (PrivateKey) ks.getKey(alias, pass);
        Certificate[] chain = ks.getCertificateChain(alias);
        List<X509Certificate> certs = new ArrayList<>();
        for (Certificate c : chain) {
            certs.add((X509Certificate) c);
        }

        ApkSigner.SignerConfig signerConfig = new ApkSigner.SignerConfig.Builder("MirrorDroid", privateKey, certs).build();
        ApkSigner signer = new ApkSigner.Builder(Collections.singletonList(signerConfig))
            .setInputApk(inputApk)
            .setOutputApk(outputApk)
            .setMinSdkVersion(24)
            .setV1SigningEnabled(true)
            .setV2SigningEnabled(true)
            .setV3SigningEnabled(true)
            .build();
        signer.sign();

        ApkVerifier verifier = new ApkVerifier.Builder(outputApk).build();
        ApkVerifier.Result result = verifier.verify();
        if (!result.isVerified()) {
            System.err.println("APK signature verification failed: " + result.getErrors());
            System.exit(2);
        }
        System.out.println("APK signed and verified (v1=" + result.isVerifiedUsingV1Scheme()
            + ", v2=" + result.isVerifiedUsingV2Scheme()
            + ", v3=" + result.isVerifiedUsingV3Scheme() + ")");
    }
}

