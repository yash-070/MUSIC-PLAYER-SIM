from OpenSSL import crypto

k = crypto.PKey()
k.generate_key(crypto.TYPE_RSA, 2048)

cert = crypto.X509()
cert.get_subject().C = "IN"
cert.get_subject().ST = "State"
cert.get_subject().L = "City"
cert.get_subject().O = "MusicServer"
cert.get_subject().OU = "CNProject"
cert.get_subject().CN = "localhost"

cert.set_serial_number(1000)
cert.gmtime_adj_notBefore(0)
cert.gmtime_adj_notAfter(365*24*60*60)

cert.set_issuer(cert.get_subject())
cert.set_pubkey(k)

cert.sign(k, 'sha256')

open("server_cert.pem", "wb").write(
    crypto.dump_certificate(crypto.FILETYPE_PEM, cert)
)

open("server_key.pem", "wb").write(
    crypto.dump_privatekey(crypto.FILETYPE_PEM, k)
)

print("SSL certificate generated.")