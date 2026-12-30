"""Acid Rain, the map the imports are built in, as an ordinary package from
the game's own DM-AcidRain.LIN.

A .LIN is a recording of the reads made while loading, so the package's
pieces are in it in another order. PIECES says which goes where: (place in
the .LIN, place in the package, length), worked out once from a run of the
game (uc2unlin.py). It holds numbers only, nothing of the game.
"""
import base64
import hashlib
import struct
import zlib

LIN_SHA1 = '0d7da9fca92e1c164e82535155696002fe5d292b'
PACKAGE_SHA1 = 'ff4999f041aacf7d463ad0a39a70b6a3825870e0'
SIZE = 3006614
PIECES = (
    'c-k$O2Xs_bw1&TAGAYd5NoEK#_uiQS(k3K9dhZ>4C?Z7=5rfjDJc>x~2!T+fhAJ&|LJOgW4v!M5N)G}e9qCOlZ|7dJ'
    'R@VAvuYLCU_dffS3+CUS56%A(SCaTBC;->90OR+VK$!I+fWm#EnHdg=)<7~|JGkWyAtE}Ax21h3GTtjZ<D-vgxx`AJ'
    'Lk_-w49x?e#SsTtPat+T3>*_q;Kl%cw8B3V!Wo+tz#kSklp0Q#T>;b<4xSdyiM;`|m3fn=hg17d0AbP4ZEH9^?gp?;'
    'IO<Y3gGHx=!7m)E1d=8GxmUu;iwGpQ73?Y-!GkV=oC}31)grjiCy-JSe^1Q_3J(aRlPa3pL@;SuAT`qAySxZ4R<ba)'
    'DLnhk$;DI)TO|I9rcTnQSa8YM?O!-KGTp*_vA1mQWXMbl10=^2Eu7frSXd|afi0cfpKD>2*rUF5vTlKetzy3*JY<oD'
    'ZDOC=#!1~J7V?Crv~_ZPwS{iNZ@zZ2X`_W7#lKfOClj_>=pcMXxc*KHt;MH!dnc!|EesV-|JF&beHLa2SLxuybI?Md'
    ')S=q<PG<dP)~B{``=b_$icfM!C)-X~SS@y2CntkXS~wtlQuxhz@ezI`JnO0jZ=Cp~I@uo-M6THH3cm;qVuKE8tDLk>'
    '3Ziubc=C^vbA5w2Era((xJZ~AM95nBzg;edG`1S{Iaghb{lQ8%i4&OXqF660QgT)bNA|NC@yA_r(eNj+i_WC$F6MpE'
    'Ut0L#Kr2t=N7QW>&qr7d&9{V4kFqjC{5#%taWTcpQn82LbFnkc$`0ZE!jtD&=_;If-$n6-R#L=2^MQ++=~kM^ng%>}'
    'F?Y2Y^Pup;^;X&n7kT0$bc2;4;y>@HXxM6Hws4u}F1GHl(kKW9y>?M}ua$QH3+KBQB)x1fS%YEnt%7813Z_&HWQRpk'
    '`EoD^CFZCCk=U;W8+z^wPrnw-df_x%B%faornhjIJ(6$l1ye)jYN$lA>tQgl!aq17>GCp|O|rf|XC%en26II0w_K6r'
    'y$d$<uPhjeCoqJJGVo=CNS;*)p<w}7_<1DF>x7W>4IEn^$(+R@v>hh>U!oB9VxjbuIMY8a#Ln1IUJ0j^D#X6{P@I7l'
    '=9O{t>xZ@YRrqXzjhj-p(G}dBENP=p2)wB7rcEUqd#b^fL2gR_Xk(~N)^41eBcp6om0JCf;zl2DW3I#rp6KR(CfJD1'
    '@8?Nw=1#S7U+j^oZr1!_qjDI0I?K)b`8H%*aVyQu`o%V0i~rSmZtg6%F;(i&W1*XAt8B);Ua;8BrFAw=h)>t0ZZ2#z'
    '<4;=VrbMO<OR(&<)ovQ^GVPnzxEY&mW1Ecamf@z=0UPmR|7C-l*@tY#dbQf<CjF?52V$?Y+0DTm8@KZ{X9}OTku0@M'
    '+2f|h6&qHm!<55rzW&QbT49LKb<^pcjRBJTq8n~L3$Wu94IA#b`7O-O0kQXe=w_MI&MPTyw`XpO^z)D^^S%<ESJ*BK'
    'E$mcTS;<a!@##=lC90+!RWuBCt9(-1ZuGNNQ;Df($1b@zy(%>u*%>AEnO;QY<fnGh^7m9RmG4^FQN*WmjLNc(CO7a)'
    '%&vCYN&KZrDu?F!4Eu(XD#Lr)IW2ldlu}tR($1&CIl^DvRScb9l~%bYc4>2l2`7)Xb4a*u8I`g>+wsV}?aQikoouJS'
    '#Q&|5%)88C#J^ruC3m`=FsaGC+A3*>J%;^NJ(b&Ob`qtYQB73lukf;5>_?iaxE9-aAn`YUuF`9XomvwASu>S7qrHZn'
    '5nrfeEH(8k6An$cb4+@v=hrF~2b=K+w^uovVW*JHJGG<A&<e#2`+_bqZ>E`VkFF~5S#~OmPkJwvYkTe768#hVs}wzJ'
    'N3KSO4N&RyyP4OsAu0_kn0YZm<?<yn&S~Lhxn|wGBUMIk_8B@?3opzyb)FP1d(F<p{JUn9O3F<;%_QdQpH;H|jxu6e'
    'CrZpacHWCUaGHv~Low{(GgK}-vU5}PJe?`)l5Y0T@L4K5ABzUL`<gCN`7_I`;qxUb6W_?XOI`u1R2*4m9LHLfIeB*W'
    'iT%_jm8u~MlO;~O%_>zw6;25!ZBZE%rWp6stW1@|HpR&6rf{y;oVWK@m4bGK>f*C5OQl_eV)Rvk-74ejoAoKYS7k>b'
    'h59nr*N0Uq1)2TU^{7got{8Qzd`zX5S26bBd*S{*g<|6GJEL+p*3`CEcuaAHQ0en6=VXnN%v|>UA^l(4)I9aP^ki9u'
    '<HBt(s8p_~a8tO(MV0?5DaIY~TDW)>h0Zdz{Z*BK8VVEhd-A4A-={vKZc}cnOsc0Cy*K!d%JBw@u?J_|mG$~W;Wx2&'
    'xhI;ND4Z92%?B!PK2zu_xvzYp^37p0$IRy{9a<=O#pmn`sY7{(QMdLlWv{hVjD8p`yrZ>3Wf{BcU+Kwovu}_7r}C_w'
    'S)a5#m2&MBMv9MS)u_1JjPDQC$o$^)c_sX^qZy}^LnEhz*YK(C)F|2A^if<I2YM(Zi=LhZHG+FfoyC8OTVrN*Gv<6<'
    '!{1*q_T!N#jX7VLHTfY<<BK5*Eu~ibk~EqfF#S)K)TEEi_zO#Ej2UP4$$jCUQp`U2skFwKab~{rg}<4kP*>LRT3HR('
    '6oo>f;dv#EjW^By52z*@W|%S02(O;2&_jG`)X|7ps&G>5_PQE*>E>K*gqwZn$-jl0tWY>2ysn<ciwuQ%60=bwjlG8z'
    '<GfND%h*#2cZ6RE2b@<}A$sOF5uZ1vo{h~kmgkv0mfb?*_y0^ilUr)+u{vlh@0|1fH3}7XV3RZF#xRW%AJ(_maE;_@'
    '4m7FNgt1cR#tueG%?tdjF}$^d|MK50<26PlI}H6Tg^4ir-w-|}_WW7}PtdsE$@FP1-1HaI=TG5EolT#h6pf57rcX2B'
    'G5yRlCs+7g7t<$jqQ<nY4&$6@K2>94Z*%Rwovv}Cr^Cpr)C`Roy&bsn@4lHD<NG*_eqJ+IWBUNJC$}xocrw8BAHPte'
    '%s_MA--QpI*Nu5QERr0>ULybgU9Qo4q{G<D8`fwnn(g3<_)J=>@z(+eXQbxsGBkc&V`^K!MWf3@-I!}<mdv%moNMAX'
    'jec1U3QC-X+0q-YbfYKh?$`Kvx5K!j6Ao%z+v70amZ66<KHevG@&D(zh9}2iyeI!WBWrijVeAq0yvDZKW*y=#X}r!g'
    '=XxnzL%w(9iAU$l8ppTm)Rj1^uWNMod5n3R-qLXF)s6F^>fail?l(0zx~q{Y>zH4+jgK^1tL7feej<CbkjLzwry3Da'
    '9^*{&Jk!|qnTJ5p?|ZKCw5^A$!vDU|xYf;Lyz{5LlDRgR^`HM%W6}YWSH0ILaNc9=-(!I~jubPO^H!b2D;|mm<`+U|'
    '#WfGzWiNLR*BO1=W1NAp5juVDdAOYaA?Vb}zV9*4-h;vg9(%|Up61f!9qgfz#JL!$Q#8m+veco9uJdxHnO8%f&d35@'
    'Bd@|mbWS<EMqbN>FS|@GTU4h-WiOrNd6Sl;GpwQ4JjcrDteNrQ94oJr*ThSh=qy!Dr+#a%(I@umI(<8N8J~al*3fy?'
    '-)r<|dQF|AVP4}79bQYvlIA7N0q&+cwbyuABy(l8)fv0fON3}XlB_fNkk_d5(GHUP5wG!9x%HjS=^QWF@-|!AMKqlC'
    'GC}roQXideSG}wip9_6;c3n61*BGHQ{gIbwiJ3f3=fEqk@h#j_`087e2MfP?@5L{?M7Vy4kIV#lpKsI&DdWQ{_3XD<'
    'XJ$Dc10?tRTXoc`K8A?Bv-Da<T^}o@4&nQB=JfR$J@&6~{gFO0#Ao$E9X-`&tmF5GbZ$)bu}iq<VV%KieLNC&9Fev7'
    '$Hy}9-*i+b_KlCKGS|ZsvTr`T?Vk#N`_9Lkih<mhJ9+g7`(xoY<%$s_V<ScT>}ti(Rs`_z`XXF-5Jk<g@?I)il(i$H'
    '8I~zy??h4OSpx41!ku?fBvg#UQcChlisr9A2@H*ryRvCCB|68E^D&ek7ELuh5m{RLq($>~W*l8Ta5*!YnjwisoC`;z'
    '`EFAj{#uY17DLXcL>@{(AC!(E<!Ky?Wvx?d#qjyiM26<SHyXr{7~to<d<TULjN#l@iN?HR=EV?S&QGeubY{eGe18HD'
    '<qiMe_82l7`U$Tjcfr#bl4qJaQzBzIINZ;)lAza%<x=egLuc#uv9!$aBiozWgJKz2A(0X;S@%h?)HvqnXgE}yA4_hQ'
    '89!!4EFqWt+>)_j2VyDQE`gjv@W+K%9=z}~)Gg=mlUULlnQ=x~qy~<7!X*9#`4Hc++N{I4(sA^Ok7rt>?5_rKWMwCk'
    'D!DIfAvLZZPnPsy+qQ9(f1F_Kqb}db*t+pFmzX<y$I<gI)4$R1IFwfLR8i%dbWR*;7ZUkhzSq877DvNg@ic5I=jyXK'
    'w&j?0&_D7sIXj-xqQ6OLKcO#0r{p!Ts$b5}cy`JjDOcamq8zjS8$a<g=w>{_<o#K)xgXCt)4sN~pV#-}DcUH26TimO'
    '%aUa1X_FC;yIcbMWy9#Z<EbZc^1s1<6fRE^C4`p>zjG$BeV@D=hZiSK`ZND~`GjzW@Cn%?{|^xYM?n'
)


def unpack(lin_path):
    """The package's bytes; ValueError if the .LIN is another release's."""
    d = open(lin_path, 'rb').read()
    if hashlib.sha1(d).hexdigest() != LIN_SHA1:
        raise ValueError('DM-AcidRain.LIN is not the one this port was made for')
    q = zlib.decompress(base64.b85decode(PIECES))
    out = bytearray(SIZE)
    for at, to, n in struct.iter_unpack('<3I', q):
        out[to:to + n] = d[at:at + n]
    if hashlib.sha1(out).hexdigest() != PACKAGE_SHA1:
        raise ValueError('Acid Rain did not unpack right')
    return bytes(out)
