from glob import glob
import os

from setuptools import find_packages, setup

package_name = 'bird_nose_stimulus'

setup(
    name=package_name,
    version='0.0.1',
    packages=find_packages(exclude=['test']),
    data_files=[
        ('share/ament_index/resource_index/packages', ['resource/' + package_name]),
        ('share/' + package_name, ['package.xml']),
        (os.path.join('share', package_name, 'launch'), glob('launch/*.launch.py')),
        (os.path.join('share', package_name, 'config'), glob('config/*.yaml')),
    ],
    install_requires=['setuptools'],
    zip_safe=True,
    maintainer='Samarth Kabbur',
    maintainer_email='samarthKabbur@users.noreply.github.com',
    description='Simulated nest location and noisy acoustic bearing source.',
    license='TODO',
    tests_require=['pytest'],
    entry_points={
        'console_scripts': [
            'bearing_stimulus = bird_nose_stimulus.bearing_stimulus:main',
        ],
    },
)
