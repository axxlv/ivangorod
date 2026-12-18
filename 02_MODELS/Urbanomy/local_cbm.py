"""Автономное чтение только комплектной модели Urbanomy 0.3.3.
При наличии catboost в analysis.py результаты двух реализаций сверяются.
"""
import hashlib
import struct
import numpy as np

MODEL_SHA = 'a39448f9521fc533f86594f541962d0780a35439b4bbd5a443f23dbb5ba530b0'

# Идентификаторы категорий CatBoost (CityHash v1, знаковый int32).
USES = dict(RESIDENTIAL=1122424669, BUSINESS=-245163240, INDUSTRIAL=504681631,
            TRANSPORT=924593621, AGRICULTURE=-1550882718, RECREATION=888333297,
            SPECIAL=-638162829, missing=-850548081)
MORPH = dict(zip(['missing','low-rise non-residential','individual residential',
    'low-rise model','mid-rise','mid-rise non-residential','mid-rise microdistrict',
    'mid-rise block','central model','high-rise non-residential',
    'high-rise soviet microdistrict','high-rise modern microdistrict'],
    [-850548081,778564110,2033188927,-2078155512,-970801940,-2108941572,
     785518347,1884718048,1906162938,-356856409,-2073828720,1878272564]))

def combine(a, b):
    m = 0x4906ba494954cb65
    return m*(a+m*b) % (1<<64)

class LocalCBM:
    """Симметричные деревья со скалярным откликом и шестью CTR."""
    def __init__(self, path):
        buf = path.read_bytes()
        if hashlib.sha256(buf).hexdigest() != MODEL_SHA:
            raise ValueError('Нужна точная версия модели 0.3.3')
        def read(p, fmt='I'):
            return struct.unpack_from('<'+fmt, buf, p)[0]
        def ptr(p):
            return p+read(p)
        def field(t, i):
            v = t-read(t,'i')
            return t+read(v+4+i*2,'H')
        def ref(t, i):
            return ptr(field(t,i))
        def vec(t, i, dtype='<i4'):
            v = ref(t,i)
            return np.frombuffer(buf,dtype,read(v),v+4)
        def tables(t,i):
            v = ref(t,i)
            return [ptr(v+4+j*4) for j in range(read(v))]
        def name(t,i):
            p = ref(t,i)
            return buf[p+4:p+4+read(p)].decode()
        t = ref(ptr(8),1)
        self.names = [name(x,4) for x in tables(t,5)]
        self.cat = [name(x,2) for x in tables(t,4)]
        self.feature_names_ = self.names+self.cat
        assert self.cat == ['land_use','morphotype']
        self.borders = [vec(x,3,'<f4') for x in tables(t,5)] + [
            vec(x,1,'<f4') for x in tables(t,7)]
        self.bias = vec(t,16,'<f8')[0]
        self.leaves = vec(t,8,'<f8').reshape(-1,64)
        assert np.all(vec(t,2)==6) and self.leaves.shape==(2840,64)
        # Независимая сверка двух кодировок всех разбиений в CBM.
        split = vec(t,1)
        packed = vec(t,17,'<u4')
        self.col = packed & 65535
        self.cut = packed >> 24
        offsets = np.cumsum([0]+list(map(len,self.borders)))
        np.testing.assert_array_equal(offsets[self.col]+self.cut-1,split)
        assert np.all((packed>>16 & 255)==0)
        self.stats = []
        p = read(4)+12
        for i in range(4):
            a = ptr(p+4)
            h = ref(a,1)
            lookup = {read(j,'Q'):read(j+8) for j in range(h+4,h+4+read(h),12)
                      if read(j,'Q') != (1<<64)-1}
            data = vec(a,2,'u1').view('<i4')
            if i in (0,2):
                stats = [(int(y),int(x+y)) for x,y in data.reshape(-1,2)]
            else:
                denom = read(field(a,3))
                stats = [(int(x),denom) for x in data]
            self.stats.append({k:stats[v] for k,v in lookup.items()})
            p += 4+read(p)
        assert p==len(buf)
        assert set(self.stats[0])=={combine(0,v) for k,v in USES.items() if k!='missing'}
        assert set(self.stats[3])=={combine(0,v) for v in MORPH.values()}
        assert set(self.stats[2])=={combine(k,i) for k in self.stats[0] for i in (0,1)}
        assert sum(d for x,d in self.stats[0].values())==sum(x for x,d in self.stats[3].values())
        self.mix_border = read(ref(ref(ref(ref(tables(t,7)[4],0),0),0),1)+8,'f')
        assert self.names[83]=="lag500_mxi" and self.mix_border==0.5007264614105225

    def predict(self, df):
        values = df[self.names].to_numpy(dtype=np.float32)
        extra = []
        for use, morph, lag in zip(df.land_use, df.morphotype, values[:,83]):
            k = combine(0,USES[use])
            # Сохраняем именно регистр токенов, переданных LandPriceEstimator.
            mk = combine(0,MORPH[morph]) if morph in MORPH else None
            a,b = self.stats[0].get(k,(0,0))
            c,d = self.stats[1].get(k,(0,4094))
            e,f = self.stats[2].get(combine(k,int(lag>self.mix_border)),(0,0))
            g,h = self.stats[3].get(mk,(0,1694))
            extra.append([(a+p)/(b+1) for p in (0,.5,1)]+[c/(d+1),e/(f+1),g/(h+1)])
        features = np.column_stack((values,np.float32(extra)*15))
        bins = np.stack([np.searchsorted(b,x,side='left') for b,x in zip(self.borders,features.T)])
        assert np.isfinite(features).all()
        route = (bins[self.col]>=self.cut[:,None]).reshape(-1,6,len(df))
        leaf = np.sum(route*(1<<np.arange(6))[None,:,None],axis=1)
        return self.bias + self.leaves[np.arange(len(leaf))[:,None],leaf].sum(axis=0)


