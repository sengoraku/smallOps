import os
dirnames = os.listdir('.')
for dirname in dirnames:
    if dirname.endswith('.tmp'):
        os.remove(dirname)