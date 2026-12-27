package app.link.mobile;

import android.security.keystore.KeyGenParameterSpec;
import android.security.keystore.KeyProperties;
import java.nio.charset.StandardCharsets;
import java.security.*;
import java.util.Base64;
import javax.crypto.*;
import javax.crypto.spec.GCMParameterSpec;

/** Local authenticated encryption. Account sessions use a separate Keystore alias. */
final class ResumeLink {
    private static final String ALIAS="link.resume.v1";
    private static synchronized SecretKey key(String alias,boolean create)throws Exception {
        KeyStore store=KeyStore.getInstance("AndroidKeyStore");
        store.load(null);
        SecretKey key=(SecretKey)store.getKey(alias,null);
        if(key!=null)return key;
        if(!create)throw new KeyStoreException();
        KeyGenerator gen=KeyGenerator.getInstance(KeyProperties.KEY_ALGORITHM_AES,"AndroidKeyStore");
        gen.init(new KeyGenParameterSpec.Builder(alias,KeyProperties.PURPOSE_ENCRYPT|KeyProperties.PURPOSE_DECRYPT)
            .setKeySize(256).setBlockModes(KeyProperties.BLOCK_MODE_GCM)
            .setEncryptionPaddings(KeyProperties.ENCRYPTION_PADDING_NONE).build());
        return gen.generateKey();
    }
    static String seal(String id,String url)throws Exception {
        return seal(ALIAS,id,url);
    }
    static String seal(String alias,String id,String url)throws Exception {
        Cipher cipher=Cipher.getInstance("AES/GCM/NoPadding");
        cipher.init(Cipher.ENCRYPT_MODE,key(alias,true));
        cipher.updateAAD(id.getBytes(StandardCharsets.UTF_8));
        Base64.Encoder encoder=Base64.getEncoder();
        return encoder.encodeToString(cipher.getIV())+"."+encoder.encodeToString(cipher.doFinal(url.getBytes(StandardCharsets.UTF_8)));
    }
    static String open(String id,String sealed)throws Exception {
        return open(ALIAS,id,sealed);
    }
    static String open(String alias,String id,String sealed)throws Exception {
        int split=sealed.indexOf('.');
        Base64.Decoder decoder=Base64.getDecoder();
        byte[] iv=decoder.decode(sealed.substring(0,split));
        Cipher cipher=Cipher.getInstance("AES/GCM/NoPadding");
        cipher.init(Cipher.DECRYPT_MODE,key(alias,false),new GCMParameterSpec(128,iv));
        cipher.updateAAD(id.getBytes(StandardCharsets.UTF_8));
        return new String(cipher.doFinal(decoder.decode(sealed.substring(split+1))),StandardCharsets.UTF_8);
    }
}
